"""Command line: extract methods, findings and limitations from papers with a local model.

Example:  .venv/bin/python -m thesis_agent.extract_cli --paper 3 --model <name-from-ollama-list>
"""
import argparse
import sys

from thesis_agent.core.budget import BudgetExceeded, BudgetGuard
from thesis_agent.config import Settings
from thesis_agent.fields import ConfigError, load_fields
from thesis_agent.store.db import connect
from thesis_agent.stages.extract import extract_paper
from thesis_agent.core.guard import ConfidentialPaperError
from thesis_agent.core.policy import ProviderPolicyError
from thesis_agent.providers.base import LLMProvider
from thesis_agent.providers.registry import make_provider


def main(argv: list[str] | None = None, provider: LLMProvider | None = None) -> int:
    ap = argparse.ArgumentParser(prog="extract_cli", description=__doc__.splitlines()[0])
    ap.add_argument("--paper", type=int, action="append", default=[], metavar="ID", help="paper id (repeatable)")
    ap.add_argument("--all", action="store_true", help="every paper in the database")
    ap.add_argument("--model", help="Ollama model name (see: ollama list)")
    ap.add_argument("--force", action="store_true", help="re-extract even if already done")
    args = ap.parse_args(argv)

    if not args.paper and not args.all:
        print("Choose --paper ID (repeatable) or --all.", file=sys.stderr)
        return 2
    try:
        settings = Settings()
        fields = load_fields(settings.fields_path)
        template = settings.template_path.read_text(encoding="utf-8")
    except ConfigError as e:
        print(" ".join(str(e).split()), file=sys.stderr)
        return 2
    except OSError:
        print(f"Prompt template not found: {settings.template_path}. It should be at config/prompts/system.md.", file=sys.stderr)
        return 2
    if provider is None:
        model = args.model or settings.llm_model
        if not model:
            print("Pass --model NAME (the model you downloaded; run 'ollama list' to see it).", file=sys.stderr)
            return 2
        try:
            provider = make_provider(settings.llm_provider, model, settings)
        except ConfigError as e:
            print(" ".join(str(e).split()), file=sys.stderr)
            return 2

    conn = connect(settings.db_path)
    budget = BudgetGuard(conn, settings.monthly_cap_eur)
    names = {r["id"]: r["filename"] for r in conn.execute("SELECT id, filename FROM papers ORDER BY id")}
    ids = list(names) if args.all else args.paper

    extracted = skipped = failed = 0
    for pid in ids:
        if pid not in names:
            print(f"paper {pid}: not found")
            failed += 1
            continue
        try:
            res = extract_paper(conn, pid, provider, settings, budget=budget, force=args.force,
                               fields=fields, template=template)
        except (ConfidentialPaperError, ProviderPolicyError, BudgetExceeded) as e:
            print(f"{pid}  {names[pid]}  refused: {e}")
            failed += 1
            continue
        except Exception as e:  # one bad paper must not stop the whole run
            print(f"{pid}  {names[pid]}  failed: {type(e).__name__}: {e}")
            failed += 1
            continue
        stats = res.record.stats if res.record else {}
        line = f"{pid}  {names[pid]}  {res.status}"
        if res.record:
            line += f"  verified={stats.get('verified', 0)} rejected={stats.get('rejected', 0)}"
        if res.error:
            line += f"  ({res.error})"
        print(line)
        if res.status == "done":
            extracted += 1
        elif res.status == "failed":
            failed += 1
        else:
            skipped += 1
    print(f"Finished: {extracted} extracted, {skipped} skipped, {failed} failed.")
    conn.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
