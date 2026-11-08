"""Fields routes: read and edit config/fields.yaml. The file stays the source of truth; the app state follows it."""
from fastapi import APIRouter, Depends, HTTPException, Request

from thesis_agent.api.schemas import FieldsIn, FieldsOut
from thesis_agent.fields import ConfigError, check_fields, load_all_fields, load_fields, write_fields
from thesis_agent.stages.prompts import load_template, prompt_hash
from thesis_agent.store.runs import current_done_hashes


def routes(get_conn) -> APIRouter:
    router = APIRouter()

    def refresh(state) -> None:
        """Re-read the file and the template into the app state, so out_of_date uses what is on disk now."""
        try:
            state.fields = load_fields(state.settings.fields_path)
        except ConfigError:
            if any(f.enabled for f in load_all_fields(state.settings.fields_path)):
                raise
            # every field switched off by hand: keep the last good fields for the pages that only read them; state_out reports the warning
        try:
            state.template = load_template(state.settings.template_path)
        except ConfigError:
            pass  # keep the last good template

    def state_out(state, conn) -> dict:
        now = prompt_hash(state.template, state.fields)
        stale = sum(1 for h in current_done_hashes(conn).values() if h != now)
        everything = load_all_fields(state.settings.fields_path)
        path = str(state.settings.fields_path)
        warning = None if any(f.enabled for f in everything) else (
            f"No field is switched on in {path}, so extraction will not start until you switch at least one on "
            "(or fix the file by hand and press Revert).")
        return {"fields": [f.model_dump() for f in everything], "prompt_hash": now, "out_of_date_papers": stale,
                "path": path, "warning": warning}

    def keep_aliases(items: list, path) -> list:
        """The page does not edit aliases (they are hand-written in the file), so a row sent without an
        "aliases" key keeps the aliases the file has for that field name; an explicit list replaces them."""
        try:
            stored = {f.name: f.aliases for f in load_all_fields(path)}
        except ConfigError:
            return items  # a broken file has nothing to keep; check_fields reports the rows' own problems
        return [{**item, "aliases": list(stored[item["name"]])}
                if isinstance(item, dict) and "aliases" not in item and isinstance(item.get("name"), str)
                and stored.get(item["name"]) else item
                for item in items]

    @router.get("/api/v1/fields", response_model=FieldsOut)
    def get_fields(request: Request, conn=Depends(get_conn)) -> dict:
        state = request.app.state
        try:
            refresh(state)  # picks up a hand edit of the file
            return state_out(state, conn)
        except ConfigError as e:
            raise HTTPException(422, str(e))

    @router.put("/api/v1/fields", response_model=FieldsOut)
    def put_fields(body: FieldsIn, request: Request, conn=Depends(get_conn)) -> dict:
        state = request.app.state
        path = state.settings.fields_path
        try:
            specs = check_fields(keep_aliases(body.fields, path), str(path))
            write_fields(path, specs)
        except ConfigError as e:
            raise HTTPException(422, str(e))
        except OSError as e:
            raise HTTPException(500, f"{path} could not be saved: {e.strerror or e}. Nothing was changed.")
        try:
            refresh(state)
            return state_out(state, conn)
        except ConfigError as e:  # the file was just validated, so this is a race with a hand edit
            raise HTTPException(422, str(e))

    return router
