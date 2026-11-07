"""Turn a paper into an ExtractionRecord. The model proposes claims; code verifies every quote."""
import hashlib
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from typing import Callable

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
from thesis_agent.store.runs import (
    create_run, current_run, finish_run, find_resumable, load_chunks, load_record, reopen_run, save_chunk,
)

CANCELLED = "Cancelled by the user."
RETRY_HINT = "\n\nYour last answer was not valid JSON. Return only JSON."


@dataclass
class ExtractionStatus:
    status: str  # done | skipped_long | skipped_scanned | skipped_unchanged | failed | cancelled
    record: ExtractionRecord | None = None
    error: str | None = None


def load_extraction(conn: sqlite3.Connection, paper_id: int) -> ExtractionRecord | None:
    run = current_run(conn, paper_id)
    return load_record(conn, run["id"]) if run else None


def _skipped(conn, paper_id, provider, version, status, message) -> ExtractionStatus:
    run_id = create_run(conn, paper_id, provider.name, provider.model, version)
    finish_run(conn, run_id, status, None, message)
    return ExtractionStatus(status)


def _ask(provider: LLMProvider, system: str, user: str) -> tuple[str, dict] | None:
    """One chunk: ask, and on invalid JSON ask once more. (raw reply, parsed object), or None if still invalid."""
    for attempt in range(2):
        raw = provider.complete_json(system, user if attempt == 0 else user + RETRY_HINT)
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return raw, data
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
    on_progress: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> ExtractionStatus:
    """`on_progress(chunk_index, chunk_count)` runs before each model call and after each chunk finishes.
    `should_cancel()` is checked before each model call; when True the run ends 'interrupted' (saved chunks
    stay, a later run resumes) and the status is 'cancelled'."""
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

    shas = [_sha(c.text) for c in chunks]
    saved: dict[int, str] = {}
    run_id = None
    prior = None if force else find_resumable(conn, paper_id, provider.model, version)
    if prior is not None:
        old = load_chunks(conn, prior["id"])
        if all(i < len(shas) and shas[i] == sha for i, (_, sha) in old.items()):
            run_id, saved = prior["id"], {i: raw for i, (raw, _) in old.items()}
            reopen_run(conn, run_id)
    if run_id is None:
        run_id = create_run(conn, paper_id, provider.name, provider.model, version)

    def end(status: str, error: str) -> None:
        try:  # a failure while recording must not mask the original error
            finish_run(conn, run_id, status, None, error)
        except Exception:
            pass

    try:
        return _run_chunks(conn, run_id, provider, system, names, pages, chunks, shas, saved,
                           on_progress, should_cancel)
    except ProviderUnavailable as e:
        end("interrupted", str(e))
        return ExtractionStatus("failed", error=str(e))
    except Exception as e:  # a bug: recorded as failed, never resumed
        end("failed", f"{type(e).__name__}: {e}")
        raise
    except BaseException as e:  # Ctrl-C, SystemExit: the work so far can be resumed
        end("interrupted", f"{type(e).__name__}: {e}")
        raise


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _run_chunks(conn, run_id, provider, system, names, pages, chunks, shas, saved,
                on_progress=None, should_cancel=None) -> ExtractionStatus:
    """`saved` maps chunk index to the raw reply of a chunk finished in an earlier attempt; those go through
    the same merge code as a live reply, without a model call."""
    stats: Counter = Counter()
    stats["chunks"] = len(chunks)
    candidates: dict[str, list[Claim]] = {name: [] for name in names}
    limitations: list[Claim] = []
    seen_limits: set[str] = set()
    sectors: Counter = Counter()
    tick = on_progress or (lambda i, n: None)
    for i, chunk in enumerate(chunks):
        if i in saved:
            data = json.loads(saved[i])
        else:
            if should_cancel is not None and should_cancel():
                finish_run(conn, run_id, "interrupted", None, CANCELLED)
                return ExtractionStatus("cancelled", error=CANCELLED)
            tick(i, len(chunks))
            asked = _ask(provider, system, build_user_prompt(chunk))
            if asked is None:
                stats["chunk_errors"] += 1
                tick(i, len(chunks))
                continue
            raw, data = asked
            save_chunk(conn, run_id, i, raw, shas[i])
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
        tick(i, len(chunks))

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
