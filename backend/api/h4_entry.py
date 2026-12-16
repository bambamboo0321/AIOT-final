"""Opt-in ASGI entry point. The default app:app deployment is unchanged."""
import os

from fastapi import FastAPI

import app as legacy
from h4_rpc import create_router

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(create_router(
    legacy.db_request,
    session_secret=os.environ["WEBAPP_SESSION_SECRET"],
    receiver_key=legacy.INTERNAL_KEY,
    sensor_key=legacy.SENSOR_KEY,
    webapp_origin=os.environ["WEBAPP_ORIGIN"],
))
# Keep all existing routes, including static fallback, behind the exact H4 routes.
app.mount("/", legacy.app)
