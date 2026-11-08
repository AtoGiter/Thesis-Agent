"""Control-panel settings: the switches and knobs of the home page. Rules live in store/panel.py.

`live_settings` is THE read of the switches for the server: the assistant and voice paths call it on every
request (no cache, so a change applies at the next question without a restart). A switch with a config default
(read_aloud <- THESIS_VOICE_SPEAK_REPLIES) reads as that default until the owner stores a value."""
from fastapi import APIRouter, Body, Depends, HTTPException

from thesis_agent.api.schemas import PanelSettingsOut
from thesis_agent.store.panel import PanelSettingsError, get_settings, set_settings

LOCKED = {"confirm_actions": True}
COMING_SOON = ["wake_word", "planner", "mode_plan"]


def live_settings(conn, settings) -> dict:
    """The stored panel settings, a key never stored reading as its config default (else the panel default)."""
    return get_settings(conn, defaults={"read_aloud": settings.voice_speak_replies})


def routes(get_conn, state) -> APIRouter:
    router = APIRouter(prefix="/api/v1/panel")

    def out(conn) -> dict:
        return {**live_settings(conn, state.settings), "locked": dict(LOCKED), "coming_soon": list(COMING_SOON)}

    @router.get("/settings", response_model=PanelSettingsOut)
    def read(conn=Depends(get_conn)) -> dict:
        return out(conn)

    @router.put("/settings", response_model=PanelSettingsOut)
    def write(body: dict = Body(...), conn=Depends(get_conn)) -> dict:
        try:
            set_settings(conn, body)
        except PanelSettingsError as e:
            raise HTTPException(422, str(e))
        return out(conn)

    return router
