"""FastAPI REST/WebSocket interface for the shared Modbus state."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .client import ModbusState
from .config import AppConfig

STATIC_DIR = Path(__file__).parent / "static"


class WriteRequest(BaseModel):
    point_name: str = Field(min_length=1)
    value: int | float | bool


def create_app(state: ModbusState) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await state.disconnect()

    app = FastAPI(title="AIO Field Bridge", docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/config")
    async def get_config() -> dict:
        return state.config.model_dump()

    @app.put("/api/config")
    async def put_config(config: AppConfig) -> dict:
        reconnect = await state.update_config(config)
        if reconnect:
            await state.reconnect()
        return {"config": config.model_dump(), "reconnecting": reconnect}

    @app.post("/api/connect")
    async def connect() -> dict:
        await state.connect()
        return state.status()

    @app.post("/api/disconnect")
    async def disconnect() -> dict:
        await state.disconnect()
        return state.status()

    @app.post("/api/write")
    async def write(request: WriteRequest) -> dict:
        try:
            return await state.write_point(request.point_name, request.value)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/status")
    async def status() -> dict:
        return state.status()

    @app.get("/api/data")
    async def data() -> dict:
        return {"data": state.latest_data()}

    @app.websocket("/ws")
    async def websocket(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                await websocket.send_json(state.snapshot())
                await asyncio.sleep(1)
        except WebSocketDisconnect:
            return

    return app
