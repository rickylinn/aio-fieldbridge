"""Async Modbus polling and shared application state."""

from __future__ import annotations

import asyncio
import inspect
import math
import struct
from datetime import datetime, timezone
from typing import Any

from .config import AppConfig, PointConfig


def decode_value(point: PointConfig, payload: list[int] | list[bool]) -> int | float | bool:
    """Decode a point's raw bits/registers using explicit byte and word order."""
    if point.data_type == "bool":
        return bool(payload[0])
    words = [int(v) & 0xFFFF for v in payload]
    value = None
    if point.byte_order == "big":
        try:
            from pymodbus.client import AsyncModbusTcpClient
            enum = getattr(AsyncModbusTcpClient, "DATATYPE", None)
            data_type = getattr(enum, point.data_type.upper(), None) if enum else None
            converter = getattr(AsyncModbusTcpClient, "convert_from_registers", None)
            if converter and data_type is not None:
                value = converter(words, data_type, word_order=point.word_order)
        except (ImportError, AttributeError, TypeError, ValueError):
            value = None
    if value is None:
        if point.word_order == "little":
            words.reverse()
        raw = b"".join(word.to_bytes(2, "big") for word in words)
        if point.byte_order == "little":
            raw = b"".join(raw[i:i + 2][::-1] for i in range(0, len(raw), 2))
        fmt = {"int16": ">h", "uint16": ">H", "int32": ">i", "uint32": ">I", "float32": ">f"}[point.data_type]
        value = struct.unpack(fmt, raw)[0]
    return value if point.scale == 1 else value * point.scale


def encode_registers(point: PointConfig, engineering_value: int | float) -> list[int]:
    """Encode a displayed/scaled value into raw Modbus register words."""
    raw_value = float(engineering_value) / point.scale
    if point.data_type in {"int16", "uint16", "int32", "uint32"}:
        rounded = round(raw_value)
        if not math.isclose(raw_value, rounded, rel_tol=0, abs_tol=1e-9):
            raise ValueError(f"{point.data_type} requires a whole-number value after scaling")
        raw_value = rounded

    if point.byte_order == "big":
        try:
            from pymodbus.client import AsyncModbusTcpClient
            enum = getattr(AsyncModbusTcpClient, "DATATYPE", None)
            data_type = getattr(enum, point.data_type.upper(), None) if enum else None
            converter = getattr(AsyncModbusTcpClient, "convert_to_registers", None)
            if converter and data_type is not None:
                return converter(raw_value, data_type, word_order=point.word_order)
        except (ImportError, AttributeError, TypeError, ValueError, OverflowError):
            pass

    fmt = {"int16": ">h", "uint16": ">H", "int32": ">i", "uint32": ">I", "float32": ">f"}[point.data_type]
    encoded = struct.pack(fmt, raw_value)
    if point.byte_order == "little":
        encoded = b"".join(encoded[i:i + 2][::-1] for i in range(0, len(encoded), 2))
    words = [int.from_bytes(encoded[i:i + 2], "big") for i in range(0, len(encoded), 2)]
    if point.word_order == "little":
        words.reverse()
    return words


class ModbusState:
    def __init__(self, config: AppConfig, config_path: str):
        self.config = config
        self.config_path = config_path
        self.connection_state = "disconnected"
        self.last_error: str | None = None
        self.client: Any = None
        self.worker: asyncio.Task | None = None
        self.values: dict[str, dict[str, Any]] = {}
        self.success_count = 0
        self.failure_count = 0
        self.started_at: str | None = None
        self._lock = asyncio.Lock()
        self._io_lock = asyncio.Lock()
        self._config_revision = 0
        self._stop = asyncio.Event()

    def status(self) -> dict[str, Any]:
        return {
            "state": self.connection_state,
            "error": self.last_error,
            "host": self.config.host,
            "port": self.config.port,
            "device_id": self.config.device_id,
            "poll_interval_ms": self.config.poll_interval_ms,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "started_at": self.started_at,
        }

    def snapshot(self) -> dict[str, Any]:
        return {"status": self.status(), "data": self.latest_data()}

    def latest_data(self) -> list[dict[str, Any]]:
        rows = []
        for point in self.config.points:
            row = self.values.get(point.name)
            if row is None:
                row = {"name": point.name, "register_type": point.register_type, "address": point.address, "data_type": point.data_type, "raw": None, "value": None, "unit": point.unit, "status": "waiting", "error": None, "updated_at": None}
            rows.append(row)
        return rows

    async def update_config(self, config: AppConfig) -> bool:
        """Persist and apply settings. Return True when transport must reconnect."""
        from .config import save_config
        async with self._lock:
            old = self.config
            save_config(self.config_path, config)
            self.config = config
            retained = {point.name for point in config.points}
            self.values = {name: value for name, value in self.values.items() if name in retained}
            self._config_revision += 1
            transport_changed = (old.host, old.port, old.device_id, old.timeout, old.retries) != (config.host, config.port, config.device_id, config.timeout, config.retries)
            return transport_changed and self.connection_state in {"connected", "connecting", "error"}

    async def connect(self) -> None:
        if self.worker and not self.worker.done():
            return
        self._stop = asyncio.Event()
        self.connection_state = "connecting"
        self.last_error = None
        self.worker = asyncio.create_task(self._run(), name="modbus-poller")
        await asyncio.sleep(0)

    async def disconnect(self) -> None:
        self._stop.set()
        worker = self.worker
        if worker and not worker.done():
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass
        self.worker = None
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None
        self.connection_state = "disconnected"

    async def reconnect(self) -> None:
        await self.disconnect()
        await self.connect()

    async def _run(self) -> None:
        backoff = 1.0
        try:
            while not self._stop.is_set():
                cfg = self.config
                self.connection_state = "connecting"
                try:
                    from pymodbus.client import AsyncModbusTcpClient
                    self.client = AsyncModbusTcpClient(cfg.host, port=cfg.port, timeout=cfg.timeout, retries=cfg.retries)
                    connected = await self.client.connect()
                    if connected is False or not self.client.connected:
                        raise ConnectionError(f"Could not connect to {cfg.host}:{cfg.port}")
                    self.connection_state = "connected"
                    self.last_error = None
                    self.started_at = datetime.now(timezone.utc).isoformat()
                    backoff = 1.0
                    while not self._stop.is_set():
                        await self._poll_once()
                        revision = self._config_revision
                        try:
                            await asyncio.wait_for(self._wait_revision(revision), timeout=self.config.poll_interval_ms / 1000)
                        except asyncio.TimeoutError:
                            pass
                        if self.client and not self.client.connected:
                            raise ConnectionError("Connection dropped")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.connection_state = "error"
                    self.last_error = str(exc) or exc.__class__.__name__
                    if self.client:
                        try:
                            self.client.close()
                        except Exception:
                            pass
                    self.client = None
                    if self._stop.is_set():
                        break
                    try:
                        await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                    except asyncio.TimeoutError:
                        pass
                    backoff = min(backoff * 2, 30.0)
                if self._stop.is_set():
                    break
        finally:
            if self.client:
                try:
                    self.client.close()
                except Exception:
                    pass
            self.client = None
            if self._stop.is_set():
                self.connection_state = "disconnected"

    async def _wait_revision(self, revision: int) -> None:
        while not self._stop.is_set() and revision == self._config_revision:
            await asyncio.sleep(0.05)

    async def _poll_once(self) -> None:
        # Use a stable config snapshot for this cycle; edits take effect next cycle.
        cfg = self.config
        for point in cfg.points:
            if self._stop.is_set():
                return
            updated = datetime.now(timezone.utc).isoformat()
            try:
                async with self._io_lock:
                    response = await self._read_point(point, cfg.device_id)
                if response.isError():
                    raise RuntimeError(str(response))
                raw = response.bits[:point.count] if point.register_type in {"coil", "discrete input"} else response.registers[:point.count]
                if len(raw) < point.count:
                    raise RuntimeError("Device returned fewer values than requested")
                value = decode_value(point, raw)
                shown_raw = list(raw) if len(raw) > 1 else raw[0]
                self.values[point.name] = {"name": point.name, "register_type": point.register_type, "address": point.address, "data_type": point.data_type, "raw": shown_raw, "value": value, "unit": point.unit, "status": "OK", "error": None, "updated_at": updated}
                self.success_count += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.values[point.name] = {"name": point.name, "register_type": point.register_type, "address": point.address, "data_type": point.data_type, "raw": None, "value": None, "unit": point.unit, "status": "error", "error": str(exc) or exc.__class__.__name__, "updated_at": updated}
                self.failure_count += 1

    async def _read_point(self, point: PointConfig, device_id: int) -> Any:
        method_name = {"coil": "read_coils", "discrete input": "read_discrete_inputs", "holding register": "read_holding_registers", "input register": "read_input_registers"}[point.register_type]
        method = getattr(self.client, method_name)
        kwargs = {"count": point.count}
        params = inspect.signature(method).parameters
        id_name = next((name for name in ("device_id", "slave", "unit") if name in params), "device_id")
        kwargs[id_name] = device_id
        return await method(point.address, **kwargs)

    async def write_point(self, point_name: str, value: int | float | bool) -> dict[str, Any]:
        """Write one configured coil or holding register point."""
        point = next((p for p in self.config.points if p.name == point_name), None)
        if point is None:
            raise ValueError(f"Unknown point: {point_name}")
        if point.register_type not in {"coil", "holding register"}:
            raise ValueError("Only coils and holding registers can be written")
        if self.connection_state != "connected" or not self.client or not self.client.connected:
            raise RuntimeError("Connect to the Modbus device before writing")

        async with self._io_lock:
            if point.register_type == "coil":
                if not isinstance(value, bool):
                    raise ValueError("Coil value must be true or false")
                response = await self.client.write_coil(point.address, value, device_id=self.config.device_id)
            else:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("Register value must be numeric")
                registers = encode_registers(point, value)
                if len(registers) == 1:
                    response = await self.client.write_register(point.address, registers[0], device_id=self.config.device_id)
                else:
                    response = await self.client.write_registers(point.address, registers, device_id=self.config.device_id)
            if response.isError():
                raise RuntimeError(f"Device rejected the write: {response}")
        return {"point_name": point.name, "register_type": point.register_type, "address": point.address, "value": value, "message": f"Wrote {value} to {point.name}"}
