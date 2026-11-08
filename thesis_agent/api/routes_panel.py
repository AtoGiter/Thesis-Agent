"""Control-panel settings: the switches and knobs of the home page. Rules live in store/panel.py."""
from fastapi import APIRouter, Body, Depends, HTTPException

from thesis_agent.api.schemas import PanelSettingsOut
from thesis_agent.store.panel import PanelSettingsError, get_settings, set_settings

LOCKED = {"confirm_actions": True}
COMING_SOON = ["wake_word", "planner", "mode_plan"]


def _out(conn) -> dict:
    return {**get_settings(conn), "locked": dict(LOCKED), "coming_soon": list(COMING_SOON)}


def routes(get_conn) -> APIRouter:
    router = APIRouter(prefix="/api/v1/panel")

    @router.get("/settings", response_model=PanelSettingsOut)
    def read(conn=Depends(get_conn)) -> dict:
        return _out(conn)

    @router.put("/settings", response_model=PanelSettingsOut)
    def write(body: dict = Body(...), conn=Depends(get_conn)) -> dict:
        try:
            set_settings(conn, body)
        except PanelSettingsError as e:
            raise HTTPException(422, str(e))
        return _out(conn)

    return router
