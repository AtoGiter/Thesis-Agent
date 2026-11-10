"""Project data (spec section 12): the owner's own project facts, typed once. GET the fields, PUT a partial
{key: value} (only the given keys change), POST a custom field, DELETE a custom field. Rules live in
store/panel.py. Every write returns the whole list, so the page re-renders from one answer. Foreign-Origin writes
are refused by the app's middleware. This data is never read by the assistant, the thinking layer or a provider;
only the dashboard KPI catalog reads it."""
from fastapi import APIRouter, Depends, HTTPException

from thesis_agent.api.routes_plan import json_object
from thesis_agent.api.schemas import ProjectDataOut
from thesis_agent.store import panel as store
from thesis_agent.store.panel import ProjectDataError, ProjectFieldNotFound


def routes(get_conn, state) -> APIRouter:
    router = APIRouter(prefix="/api/v1/project-data")

    def call(fn, *args) -> dict:
        try:
            return fn(*args)
        except ProjectFieldNotFound as e:
            raise HTTPException(404, str(e))
        except ProjectDataError as e:
            raise HTTPException(422, str(e))

    @router.get("", response_model=ProjectDataOut)
    def read(conn=Depends(get_conn)) -> dict:
        return store.get_project_data(conn)

    @router.put("", response_model=ProjectDataOut)
    def write(body: dict = Depends(json_object), conn=Depends(get_conn)) -> dict:
        return call(store.set_project_data, conn, body)

    @router.post("/fields", response_model=ProjectDataOut)
    def add(body: dict = Depends(json_object), conn=Depends(get_conn)) -> dict:
        if set(body) != {"label", "type"}:
            raise HTTPException(422, 'Send {"label": a name, "type": "date", "number" or "text"}.')
        call(store.add_project_field, conn, body["label"], body["type"])
        return store.get_project_data(conn)

    @router.delete("/fields/{key}", response_model=ProjectDataOut)
    def remove(key: str, conn=Depends(get_conn)) -> dict:
        return call(store.delete_project_field, conn, key)

    return router
