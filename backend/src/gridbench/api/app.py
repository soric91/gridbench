"""FastAPI application factory and CLI entry point."""

from __future__ import annotations

import argparse
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from ..engine.plant import PlantService
from ..engine.scenario import load_scenario
from ..engine.simulation import Simulation
from .routes import router, ws_router

FRONTEND_DIST = Path(
    os.environ.get("GRIDBENCH_FRONTEND", Path(__file__).resolve().parents[4] / "frontend" / "dist")
)


def create_app(sim: Simulation | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        simulation = sim or Simulation(load_scenario())
        app.state.sim = simulation
        app.state.plant = PlantService(simulation)
        await simulation.start()
        try:
            yield
        finally:
            await simulation.stop()

    app = FastAPI(title="GridBench — simulador de planta eléctrica con Modbus", lifespan=lifespan)
    origins = os.environ.get("GRIDBENCH_CORS", "http://localhost:3000,http://127.0.0.1:3000")
    app.add_middleware(CORSMiddleware, allow_origins=origins.split(","), allow_methods=["*"],
                       allow_headers=["*"])
    app.include_router(router)
    app.include_router(ws_router)
    if FRONTEND_DIST.exists():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="ui")

    @app.middleware("http")
    async def html_no_cache(request, call_next):
        """index.html names hashed bundles: never cache it, or a redeploy shows the old UI."""
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="GridBench backend")
    parser.add_argument("--host", default=os.environ.get("GRIDBENCH_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("GRIDBENCH_PORT", "8095")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(), host=args.host, port=args.port)
