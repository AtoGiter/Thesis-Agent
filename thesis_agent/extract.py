"""Turn a paper into an ExtractionRecord. The model proposes claims; code verifies every quote."""
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from thesis_agent.budget import BudgetGuard
from thesis_agent.chunking import make_chunks
from thesis_agent.config import Settings
from thesis_agent.llm import LLMProvider, ProviderUnavailable, ensure_allowed
from thesis_agent.parse import ScannedPaperError, parse_paper
from thesis_agent.prompts import PROMPT_VERSION, SYSTEM_PROMPT, build_user_prompt
from thesis_agent.quotes import normalize_text, verify_quote
from thesis_agent.schema import FIELD_NAMES, SECTORS, Claim, ExtractionRecord

RETRY_HINT = "\n\nYour last answer was not valid JSON. Return only JSON."


@dataclass
class ExtractionStatus:
    status: str  # done | skipped_long | skipped_scanned | skipped_unchanged | failed
    record: ExtractionRecord | None = None
    error: str | None = None


def load_extraction(conn: sqlite3.Connection, paper_id: int) -> ExtractionRecord | None:
    row = conn.execute(
        "SELECT record_json FROM extractions WHERE paper_id = ? AND status = 'done'", (paper_id,)
    ).fetchone()
    return ExtractionRecord.model_validate_json(row["record_json"]) if row and row["record_json"] else None


def _store(conn, paper_id, status, provider, record=None, error=None) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO extractions "
        "(paper_id, status, provider, model, prompt_version, created_at, record_json, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (paper_id, status, provider.name, provider.model, PROMPT_VERSION,
         datetime.now().isoformat(), record.model_dump_json() if record else None, error),
    )
    conn.commit()


def _ask(provider: LLMProvider, user: str) -> dict | None:
    """One chunk: ask, and on invalid JSON ask once more. None if still invalid."""
    for attempt in range(2):
        raw = provider.complete_json(SYSTEM_PROMPT, user if attempt == 0 else user + RETRY_HINT)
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


def extract_paper(
    conn: sqlite3.Connection,
    paper_id: int,
    provider: LLMProvider,
    settings: Settings,
    budget: BudgetGuard | None = None,
    force: bool = False,
) -> ExtractionStatus:
    row = conn.execute(
        "SELECT pages, is_scanned, readable FROM papers WHERE id = ?", (paper_id,)
    ).fetchone()
    if row is None:
        raise KeyError(paper_id)
    ensure_allowed(conn, provider, paper_id, budget)

    if not row["readable"]:
        return ExtractionStatus("failed", error=f"Paper {paper_id} is unreadable (corrupt or password-protected).")
    if row["is_scanned"]:
        _store(conn, paper_id, "skipped_scanned", provider, error="Scanned paper: OCR is not set up yet.")
        return ExtractionStatus("skipped_scanned")
    if (row["pages"] or 0) > settings.max_pages:
        _store(conn, paper_id, "skipped_long", provider,
               error=f"{row['pages']} pages is over the {settings.max_pages}-page limit.")
        return ExtractionStatus("skipped_long")

    if not force:
        prev = conn.execute(
            "SELECT 1 FROM extractions WHERE paper_id = ? AND status = 'done' AND prompt_version = ? AND model = ?",
            (paper_id, PROMPT_VERSION, provider.model),
        ).fetchone()
        if prev:
            return ExtractionStatus("skipped_unchanged", load_extraction(conn, paper_id))

    try:
        pages = parse_paper(conn, paper_id, settings.cache_dir).pages
    except (ScannedPaperError, ValueError, OSError, RuntimeError) as e:
        return ExtractionStatus("failed", error=f"PDF could not be read: {e}")
    chunks = make_chunks(pages, settings.chunk_chars)
    if not chunks:
        return ExtractionStatus("failed", error="The paper has no text to read.")

    stats: Counter = Counter()
    stats["chunks"] = len(chunks)
    fields: dict[str, Claim | None] = {name: None for name in FIELD_NAMES}
    limitations: list[Claim] = []
    seen_limits: set[str] = set()
    sectors: Counter = Counter()
    try:
        for chunk in chunks:
            data = _ask(provider, build_user_prompt(chunk))
            if data is None:
                stats["chunk_errors"] += 1
                continue
            raw_fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
            for name in FIELD_NAMES:
                if raw_fields.get(name) is None:
                    continue
                claim = _check(raw_fields[name], pages, stats)
                if claim is not None and fields[name] is None:
                    fields[name] = claim
            raw_lims = data.get("limitations") if isinstance(data.get("limitations"), list) else []
            for raw in raw_lims:
                claim = _check(raw, pages, stats)
                key = normalize_text(claim.quote) if claim else None
                if claim is not None and key not in seen_limits:
                    seen_limits.add(key)
                    limitations.append(claim)
            if data.get("sector") in SECTORS:
                sectors[data["sector"]] += 1
    except ProviderUnavailable as e:
        return ExtractionStatus("failed", error=str(e))

    stats.setdefault("verified", 0)
    stats.setdefault("rejected", 0)
    stats.setdefault("chunk_errors", 0)
    record = ExtractionRecord(
        fields=fields,
        limitations=limitations,
        sector=sectors.most_common(1)[0][0] if sectors else None,
        stats=dict(stats),
    )
    _store(conn, paper_id, "done", provider, record)
    return ExtractionStatus("done", record)
