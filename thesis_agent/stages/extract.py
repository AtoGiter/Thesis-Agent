"""Turn a paper into an ExtractionRecord. The model proposes claims; code verifies every quote."""
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass

from pydantic import ValidationError

from thesis_agent.core.budget import BudgetGuard
from thesis_agent.stages.chunking import make_chunks
from thesis_agent.config import Settings
from thesis_agent.core.policy import ensure_allowed
from thesis_agent.providers.base import LLMProvider, ProviderUnavailable
from thesis_agent.stages.parse import ScannedPaperError, parse_paper
from thesis_agent.fields import FieldSpec
from thesis_agent.stages.prompts import build_system_prompt, build_user_prompt, prompt_hash
from thesis_agent.core.quotes import normalize_text, verify_quote
from thesis_agent.core.schema import SECTORS, Claim, Evidence, ExtractionRecord
from thesis_agent.store.runs import create_run, current_run, finish_run, load_record

RETRY_HINT = "\n\nYour last answer was not valid JSON. Return only JSON."


@dataclass
class ExtractionStatus:
    status: str  # done | skipped_long | skipped_scanned | skipped_unchanged | failed
    record: ExtractionRecord | None = None
    error: str | None = None


def load_extraction(conn: sqlite3.Connection, paper_id: int) -> ExtractionRecord | None:
    run = current_run(conn, paper_id)
    return load_record(conn, run["id"]) if run else None


def _skipped(conn, paper_id, provider, version, status, message) -> ExtractionStatus:
    run_id = create_run(conn, paper_id, provider.name, provider.model, version)
    finish_run(conn, run_id, status, None, message)
    return ExtractionStatus(status)


def _ask(provider: LLMProvider, system: str, user: str) -> dict | None:
    """One chunk: ask, and on invalid JSON ask once more. None if still invalid."""
    for attempt in range(2):
        raw = provider.complete_json(system, user if attempt == 0 else user + RETRY_HINT)
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _check(raw, pages: list[str], stats: Counter) -> Claim | None:
    """Parse one claim and verify its quote against the paper text; None if it fails either."""
    if not isinstance(raw, dict):
        stats["rejected"] += 1
        return None
    try:
        claim = Claim.model_validate({**raw, "verified": False})
    except ValidationError:
        stats["rejected"] += 1
        return None
    found = verify_quote(claim.quote, pages, claim.page)
    if found is None:
        stats["rejected"] += 1
        return None
    stats["verified"] += 1
    return claim.model_copy(update={"page": found, "verified": True})


def _check_field(raw, pages: list[str], stats: Counter) -> Claim | None:
    """A field answer with one to three evidence passages. Unverifiable passages are dropped; the
    answer is rejected only when none of its passages is found in the paper."""
    if not isinstance(raw, dict):
        stats["rejected"] += 1
        return None
    items = raw.get("evidence")
    if not isinstance(items, list):  # older shape: one quote and page on the claim itself
        items = [{"quote": raw.get("quote"), "page": raw.get("page")}]
    value = raw.get("value")
    evidence: list[Evidence] = []
    seen: set[str] = set()
    for item in items[:5]:
        if not isinstance(item, dict) or not isinstance(item.get("quote"), str):
            continue
        try:
            claimed = int(item.get("page")) if item.get("page") is not None else None
        except (TypeError, ValueError):
            claimed = None
        found = verify_quote(item["quote"], pages, claimed)
        key = normalize_text(item["quote"])
        if found is not None and key not in seen:
            seen.add(key)
            evidence.append(Evidence(quote=item["quote"], page=found))
    if not isinstance(value, str) or not value.strip() or not evidence:
        stats["rejected"] += 1
        return None
    stats["verified"] += 1
    return Claim(value=value, quote=evidence[0].quote, page=evidence[0].page, verified=True,
                 kind=raw.get("kind") if raw.get("kind") in ("author-stated", "agent-inferred") else "author-stated",
                 evidence=evidence)


MAX_EVIDENCE = 4


def _merge_field(candidates: list[Claim]) -> Claim | None:
    """Pick the answer for one field across chunks. An answer resting only on page 1 (usually the
    abstract) loses to an answer from the body, but its passages stay as extra evidence."""
    if not candidates:
        return None
    chosen = next((c for c in candidates if any(e.page > 1 for e in c.evidence)), candidates[0])
    evidence: list[Evidence] = []
    seen: set[str] = set()
    for claim in [chosen] + [c for c in candidates if c is not chosen]:
        for e in claim.evidence:
            key = normalize_text(e.quote)
            if key not in seen:
                seen.add(key)
                evidence.append(e)
    return chosen.model_copy(update={"evidence": evidence[:MAX_EVIDENCE]})


def _assign_without_reuse(merged: dict[str, Claim | None], names: list[str], stats: Counter) -> dict[str, Claim | None]:
    """Prefer a different passage for every field: the first field (in the given name order) keeps a passage.
    A field whose every passage is already taken keeps its own passages anyway (counted as `shared`),
    because an answer with shared evidence is better than no answer."""
    used: set[str] = set()
    out: dict[str, Claim | None] = {}
    for name in names:
        claim = merged.get(name)
        if claim is None:
            out[name] = None
            continue
        free = [e for e in claim.evidence if normalize_text(e.quote) not in used]
        if not free:
            stats["shared"] += 1
            free = claim.evidence
        used.update(normalize_text(e.quote) for e in free)
        out[name] = claim.model_copy(update={"evidence": free, "quote": free[0].quote, "page": free[0].page})
    return out


def extract_paper(
    conn: sqlite3.Connection,
    paper_id: int,
    provider: LLMProvider,
    settings: Settings,
    budget: BudgetGuard | None = None,
    force: bool = False,
    *,
    fields: list[FieldSpec],
    template: str,
) -> ExtractionStatus:
    row = conn.execute(
        "SELECT pages, is_scanned, readable FROM papers WHERE id = ?", (paper_id,)
    ).fetchone()
    if row is None:
        raise KeyError(paper_id)
    ensure_allowed(conn, provider, paper_id, budget)
    version = prompt_hash(template, fields)
    names = [f.name for f in fields]
    system = build_system_prompt(template, fields, SECTORS)

    if not row["readable"]:
        return ExtractionStatus("failed", error=f"Paper {paper_id} is unreadable (corrupt or password-protected).")
    if row["is_scanned"]:
        return _skipped(conn, paper_id, provider, version, "skipped_scanned", "Scanned paper: OCR is not set up yet.")
    if (row["pages"] or 0) > settings.max_pages:
        return _skipped(conn, paper_id, provider, version, "skipped_long",
                        f"{row['pages']} pages is over the {settings.max_pages}-page limit.")

    if not force:
        prev = current_run(conn, paper_id)
        if prev and prev["prompt_hash"] == version and prev["model"] == provider.model:
            return ExtractionStatus("skipped_unchanged", load_extraction(conn, paper_id))

    try:
        pages = parse_paper(conn, paper_id, settings.cache_dir).pages
    except (ScannedPaperError, ValueError, OSError, RuntimeError) as e:
        return ExtractionStatus("failed", error=f"PDF could not be read: {e}")
    chunks = make_chunks(pages, settings.chunk_chars)
    if not chunks:
        return ExtractionStatus("failed", error="The paper has no text to read.")

    run_id = create_run(conn, paper_id, provider.name, provider.model, version)
    try:
        return _run_chunks(conn, run_id, provider, system, names, pages, chunks)
    except ProviderUnavailable as e:
        finish_run(conn, run_id, "failed", None, str(e))
        return ExtractionStatus("failed", error=str(e))
    except BaseException as e:  # never leave a run 'running'
        finish_run(conn, run_id, "failed", None, f"{type(e).__name__}: {e}")
        raise


def _run_chunks(conn, run_id, provider, system, names, pages, chunks) -> ExtractionStatus:
    stats: Counter = Counter()
    stats["chunks"] = len(chunks)
    candidates: dict[str, list[Claim]] = {name: [] for name in names}
    limitations: list[Claim] = []
    seen_limits: set[str] = set()
    sectors: Counter = Counter()
    for chunk in chunks:
        data = _ask(provider, system, build_user_prompt(chunk))
        if data is None:
            stats["chunk_errors"] += 1
            continue
        raw_fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
        for name in names:
            if raw_fields.get(name) is None:
                continue
            claim = _check_field(raw_fields[name], pages, stats)
            if claim is not None:
                candidates[name].append(claim)
        raw_lims = data.get("limitations") if isinstance(data.get("limitations"), list) else []
        for raw in raw_lims:
            claim = _check(raw, pages, stats)
            key = normalize_text(claim.quote) if claim else None
            if claim is not None and key not in seen_limits:
                seen_limits.add(key)
                limitations.append(claim)
        if data.get("sector") in SECTORS:
            sectors[data["sector"]] += 1

    fields = _assign_without_reuse({n: _merge_field(c) for n, c in candidates.items()}, names, stats)
    stats.setdefault("shared", 0)
    stats.setdefault("verified", 0)
    stats.setdefault("rejected", 0)
    stats.setdefault("chunk_errors", 0)
    record = ExtractionRecord(
        fields=fields,
        limitations=limitations,
        sector=sectors.most_common(1)[0][0] if sectors else None,
        stats=dict(stats),
    )
    finish_run(conn, run_id, "done", record, None)
    return ExtractionStatus("done", record)
