"""The thesis timeline plan (spec section 15): GET everything, CRUD for phases, tasks and milestones, quick progress,
undo, and the earned-value numbers. Rules live in store/plan.py, numbers in api/plan_kpis.py.

The first read of an empty plan loads config/plan_seed.json (Settings.plan_seed_path). Every write returns the
whole plan, so the page re-renders from one answer. "Today" for the numbers is Settings.plan_today (tests), else
the real date. Foreign-Origin writes are refused by the app's middleware.

POST /pdf prints the stored plan as an A4 landscape PDF in German or English (api/plan_pdf.py), saves it in the
export folder (Settings.export_dir, never overwriting) and returns it as a download. A sync route, so the browser
work runs in the threadpool and never blocks the event loop; one export at a time."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from thesis_agent.api import plan_pdf
from thesis_agent.api.plan_kpis import plan_stats
from thesis_agent.api.schemas import PlanOut, PlanStatsOut
from thesis_agent.store import plan as store
from thesis_agent.store.plan import NothingToUndo, PlanError, PlanNotFound


NOT_AN_OBJECT = "The request must be a JSON object."
PDF_OPTIONS = {"lang", "include_progress", "include_today"}
PDF_HELP = 'Send {"lang": "de" or "en", "include_progress": true or false, "include_today": true or false}.'


async def json_object(request: Request) -> dict:
    """The request body as a JSON object; anything else (list, string, null, malformed or empty) is a plain 422
    instead of FastAPI's list-shaped validation detail."""
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, NOT_AN_OBJECT)
    if not isinstance(body, dict):
        raise HTTPException(422, NOT_AN_OBJECT)
    return body


def routes(get_conn, state) -> APIRouter:
    router = APIRouter(prefix="/api/v1/plan")

    def today() -> date:
        return state.settings.plan_today or date.today()

    def plan_conn(conn=Depends(get_conn)):
        try:
            store.ensure_seeded(conn, state.settings.plan_seed_path, today())
        except PlanError as e:
            raise HTTPException(500, str(e))
        return conn

    def run(conn, fn, *args) -> dict:
        try:
            fn(conn, *args)
        except PlanNotFound as e:
            raise HTTPException(404, str(e))
        except NothingToUndo as e:
            raise HTTPException(409, str(e))
        except PlanError as e:
            raise HTTPException(422, str(e))
        return store.get_plan(conn)

    @router.get("", response_model=PlanOut)
    def read(conn=Depends(plan_conn)) -> dict:
        return store.get_plan(conn)

    @router.get("/stats", response_model=PlanStatsOut)
    def stats(conn=Depends(plan_conn)) -> dict:
        return plan_stats(store.get_plan(conn), today())

    @router.post("/pdf", responses={200: {"content": {"application/pdf": {}}, "description": "The PDF file"}})
    def export_pdf(body: dict = Depends(json_object), conn=Depends(plan_conn)) -> Response:
        lang, include_progress, include_today = pdf_options(body)
        if not plan_pdf.EXPORT_LOCK.acquire(blocking=False):
            raise HTTPException(409, "A PDF export is already running; try again when it has finished.")
        try:
            day = today()
            plan = store.get_plan(conn)
            doc = plan_pdf.build_plan_html(plan, lang, include_progress, include_today, day)
            header, footer = plan_pdf.header_footer(plan, lang)
            try:
                data = plan_pdf.render_pdf(doc, header, footer)
            except plan_pdf.PdfUnavailable as e:
                raise HTTPException(503, str(e))
            except plan_pdf.PdfTimeout as e:
                raise HTTPException(504, str(e))
            except plan_pdf.PdfFailed as e:
                raise HTTPException(500, str(e))
            name = plan_pdf.file_name(lang, day)
            folder = state.settings.export_dir
            try:
                path = plan_pdf.save_new(folder, name, data)
            except OSError as e:
                raise HTTPException(500, f"The PDF could not be saved in {folder}: {e.strerror or e}.")
        finally:
            plan_pdf.EXPORT_LOCK.release()
        return Response(content=data, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{path.name}"',
            "X-Saved-To": plan_pdf.quote_path(path),
        })

    @router.put("/settings", response_model=PlanOut)
    def write_settings(body: dict = Depends(json_object), conn=Depends(plan_conn)) -> dict:
        return run(conn, store.set_plan_settings, body)

    @router.post("/undo", response_model=PlanOut)
    def undo(conn=Depends(plan_conn)) -> dict:
        return run(conn, store.undo)

    @router.post("/tasks/{code}/progress", response_model=PlanOut)
    def progress(code: str, body: dict = Depends(json_object), conn=Depends(plan_conn)) -> dict:
        if set(body) != {"progress"}:
            raise HTTPException(422, 'Send {"progress": a whole number from 0 to 100}.')
        return run(conn, store.set_progress, code, body["progress"])

    for kind, add, update, delete in (
            ("phases", store.add_phase, store.update_phase, store.delete_phase),
            ("tasks", store.add_task, store.update_task, store.delete_task),
            ("milestones", store.add_milestone, store.update_milestone, store.delete_milestone)):
        _crud(router, kind, add, update, delete, plan_conn, run)

    return router


def pdf_options(body: dict) -> tuple[str, bool, bool]:
    """lang ("de" | "en", required), include_progress and include_today (true or false, default true); anything
    else is a plain 422."""
    for key in body:
        if key not in PDF_OPTIONS:
            raise HTTPException(422, f'"{key}" is not a PDF option. {PDF_HELP}')
    lang = body.get("lang")
    if lang not in ("de", "en") or not isinstance(lang, str):
        raise HTTPException(422, f'Choose the language: "de" or "en". {PDF_HELP}')
    flags = []
    for key in ("include_progress", "include_today"):
        value = body.get(key, True)
        if not isinstance(value, bool):
            raise HTTPException(422, f'"{key}" must be true or false. {PDF_HELP}')
        flags.append(value)
    return lang, flags[0], flags[1]


def _crud(router: APIRouter, kind: str, add, update, delete, plan_conn, run) -> None:
    @router.post(f"/{kind}", response_model=PlanOut, name=f"add_{kind}")
    def create(body: dict = Depends(json_object), conn=Depends(plan_conn)) -> dict:
        return run(conn, add, body)

    @router.put(f"/{kind}/{{code}}", response_model=PlanOut, name=f"update_{kind}")
    def change(code: str, body: dict = Depends(json_object), conn=Depends(plan_conn)) -> dict:
        return run(conn, update, code, body)

    @router.delete(f"/{kind}/{{code}}", response_model=PlanOut, name=f"delete_{kind}")
    def remove(code: str, conn=Depends(plan_conn)) -> dict:
        return run(conn, delete, code)
