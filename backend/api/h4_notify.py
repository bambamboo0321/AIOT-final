"""Internal FastAPI routes for H4 outbox dispatch, reminder buttons, and h4_tick.

Opt-in router; does not alter existing Worker /internal/sensor/* endpoints or app.py.
"""
from secrets import compare_digest
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field


class EventActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")
    request_id: UUID


class PendingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=50, ge=1, le=200, strict=True)


class AckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notice_key: str = Field(min_length=1, max_length=128)


ERROR_STATUS = {
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "EXPIRED": 409,
    "INVALID_ACTION": 400,
}


def notify_routes(
    call_rpc: Callable[[str, dict], object],
    receiver_key: str,
) -> APIRouter:
    if not receiver_key:
        raise ValueError("H4 notify routes require receiver_key")

    def verify_internal(x_smartintake_internal_key: str = Header(default="")):
        if not compare_digest(x_smartintake_internal_key.encode(), receiver_key.encode()):
            raise HTTPException(401, "INVALID_RECEIVER")

    router = APIRouter(tags=["H4 notifications"], dependencies=[Depends(verify_internal)])

    def run_dict_rpc(fn_name: str, payload: dict, response: Response) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        result = call_rpc(fn_name, payload)
        if isinstance(result, dict) and "error" in result:
            code = str(result["error"])
            raise HTTPException(ERROR_STATUS.get(code, 409), code)
        return result

    @router.post("/internal/discord/h4/events/{event_id}/continue")
    def continue_event(event_id: UUID, body: EventActionBody, response: Response) -> dict:
        return run_dict_rpc(
            "h4_event_action",
            {
                "p_did": body.discord_user_id,
                "p_request_id": str(body.request_id),
                "p_event_id": str(event_id),
                "p_action": "continue",
            },
            response,
        )

    @router.post("/internal/discord/h4/events/{event_id}/cancel")
    def cancel_event(event_id: UUID, body: EventActionBody, response: Response) -> dict:
        return run_dict_rpc(
            "h4_event_action",
            {
                "p_did": body.discord_user_id,
                "p_request_id": str(body.request_id),
                "p_event_id": str(event_id),
                "p_action": "cancel",
            },
            response,
        )

    @router.post("/internal/h4/tick")
    def tick(response: Response) -> dict:
        return run_dict_rpc("h4_tick", {}, response)

    @router.post("/internal/h4/outbox/pending")
    def outbox_pending(body: PendingBody, response: Response) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        items = call_rpc("h4_outbox_pending", {"p_limit": body.limit})
        return {"items": items if isinstance(items, list) else []}

    @router.post("/internal/h4/outbox/ack")
    def outbox_ack(body: AckBody, response: Response) -> dict:
        return run_dict_rpc("h4_outbox_ack", {"p_notice_key": body.notice_key}, response)

    return router
