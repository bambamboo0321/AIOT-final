"""Loopback demo entry point. No production imports."""
from pathlib import Path

from fastapi.responses import FileResponse

from .service import STATION, WATER, FOOD, create_app

app = create_app(origin="http://127.0.0.1:18085")


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/demo/config")
def config():
    return dict(station=STATION, water=WATER, food=FOOD)
