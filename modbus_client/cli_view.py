"""Rich terminal view for live Modbus values."""

from __future__ import annotations

from rich.console import Console, Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from .client import ModbusState


def render(state: ModbusState) -> Group:
    cfg, status = state.config, state.status()
    headline = Text(
        f"AIO Field Bridge  ·  Modbus TCP  {cfg.host}:{cfg.port}  ·  Device {cfg.device_id}  ·  {status['state'].upper()}  ·  {cfg.poll_interval_ms} ms  ·  {state.success_count} ok / {state.failure_count} failed",
        style="bold cyan",
    )
    if state.last_error:
        headline.append(f"  |  {state.last_error}", style="red")
    table = Table(expand=True, header_style="bold magenta", border_style="bright_black")
    for col in ("Point", "Type", "Address", "Raw value", "Scaled value", "Status", "Updated"):
        table.add_column(col, overflow="fold")
    if not state.config.points:
        table.add_row("No points configured", "—", "—", "—", "—", "—", "—")
    for point in cfg.points:
        value = state.values.get(point.name)
        if not value:
            table.add_row(point.name, point.register_type, str(point.address), "—", "—", "WAITING", "—")
            continue
        val = value["value"]
        scaled = "—" if val is None else ("ON" if val is True else "OFF" if val is False else f"{val:g}")
        if point.unit and val is not None:
            scaled += f" {point.unit}"
        raw = value["raw"]
        raw_text = "—" if raw is None else ", ".join(str(v) for v in raw) if isinstance(raw, list) else str(raw)
        status_text = "OK" if value["status"] == "OK" else f"ERROR: {value['error']}"
        updated = value["updated_at"]
        table.add_row(point.name, point.register_type, str(point.address), raw_text, scaled, status_text, updated[11:19] if updated else "—")
    return Group(headline, table)


async def run_live(state: ModbusState) -> None:
    console = Console()
    with Live(render(state), console=console, refresh_per_second=4, screen=False) as live:
        try:
            while True:
                live.update(render(state), refresh=True)
                import asyncio
                await asyncio.sleep(0.25)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
