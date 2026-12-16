"""PostgREST transport. Reuses app.db_request, never a database DSN."""
from uuid import UUID

from fastapi import APIRouter, HTTPException

if __package__:
    from .h4_http import scale_routes, sensor_routes
else:
    from h4_http import scale_routes, sensor_routes


def create_router(db_request, *, session_secret, receiver_key, sensor_key, webapp_origin):
    if len(session_secret) < 32 or not sensor_key or len({session_secret, receiver_key, sensor_key}) != 3:
        raise ValueError("Require distinct H4 credentials and a session secret of at least 32 characters")

    def rpc(name, params):
        try:
            result = db_request("POST", "rpc/h4_" + name, payload=params)
        except (HTTPException, OSError, ValueError):
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE") from None
        if not isinstance(result, dict):
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
        code = result.get("error")
        if code:
            status = {
                "NOT_A_MEMBER": 403, "DEVICE_DENIED": 403, "NOT_FOUND": 404,
                "INVALID_SAMPLE": 422, "INVALID_REQUEST": 422,
                "IDEMPOTENCY_CONFLICT": 409, "UNBOUND": 409, "VERSION_CONFLICT": 409,
                "EVENT_CONFLICT": 409, "NO_BASELINE": 409,
            }.get(code)
            if not status:
                raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
            raise HTTPException(status, code)
        return result

    def scales(identity, switch, device_id):
        actor = (dict(p_uid=str(identity), p_did=None) if isinstance(identity, UUID)
                 else dict(p_uid=None, p_did=identity))
        if switch is None:
            return rpc("status", dict(**actor, p_device_id=device_id))
        return rpc("switch", dict(**actor, p_request_id=str(switch.request_id),
                                  p_expected_version=switch.expected_version))

    def sensor(op, payload):
        name = "sensor_read" if op in ("event", "binding") else "sensor_write"
        return rpc(name, dict(p_op=op, p_payload=payload))

    routes = APIRouter()
    routes.include_router(scale_routes(scales, session_secret, receiver_key, webapp_origin))
    routes.include_router(sensor_routes(sensor, sensor_key))
    return routes
