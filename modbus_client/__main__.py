"""CLI entry point: python -m modbus_client"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
from pathlib import Path
import re
import socket
import subprocess

import uvicorn

from .cli_view import run_live
from .client import ModbusState
from .config import load_config
from .web import create_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Async Modbus TCP client with a web control page")
    parser.add_argument("--host", help="Override configured host and connect at startup")
    parser.add_argument("--port", type=int, help="Override configured Modbus TCP port")
    parser.add_argument("--web-port", type=int, default=8080, help="Web UI port (default: 8080)")
    parser.add_argument("--web-host", default="auto", help="Web bind mode: auto (localhost + private IPv4 interfaces), or a comma-separated list of explicit IPs")
    parser.add_argument("--no-web", action="store_true", help="Run the terminal view without starting the web server")
    parser.add_argument("--config", type=Path, default=Path("config.json"), help="Configuration JSON file")
    return parser.parse_args()


def web_bind_addresses(mode: str) -> list[str]:
    """Return explicit addresses; never use a wildcard bind."""
    addresses = {"127.0.0.1"}
    if mode.strip().lower() == "auto":
        private_networks = (
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )
        detected: set[str] = set()
        try:
            import psutil
            for interface_addresses in psutil.net_if_addrs().values():
                for item in interface_addresses:
                    if item.family == socket.AF_INET:
                        detected.add(item.address)
        except ImportError:
            commands = (["ip", "-o", "-4", "addr", "show"], ["ifconfig"])
            for command in commands:
                try:
                    result = subprocess.run(command, capture_output=True, text=True, timeout=2, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    continue
                if result.returncode == 0:
                    detected.update(re.findall(r"\binet(?: addr:)?\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})\b", result.stdout))
                    if detected:
                        break
        for candidate in detected:
            try:
                address = ipaddress.ip_address(candidate)
            except ValueError:
                continue
            if any(address in network for network in private_networks):
                addresses.add(str(address))
    else:
        for candidate in mode.split(","):
            candidate = candidate.strip()
            address = ipaddress.ip_address(candidate)
            if address.is_unspecified or address.version != 4:
                raise ValueError("Use explicit IPv4 addresses; wildcard addresses are not supported")
            addresses.add(str(address))
    return sorted(addresses, key=lambda address: (address != "127.0.0.1", address))


def listening_sockets(addresses: list[str], port: int) -> list[socket.socket]:
    sockets: list[socket.socket] = []
    for address in addresses:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((address, port))
            sock.listen(128)
            sock.setblocking(False)
        except OSError:
            sock.close()
            if address == "127.0.0.1":
                for opened in sockets:
                    opened.close()
                raise
            print(f"Skipping unavailable web interface {address}:{port}", flush=True)
            continue
        sockets.append(sock)
    return sockets


async def main() -> None:
    args = parse_args()
    config = load_config(args.config)
    updates = {}
    if args.host:
        updates["host"] = args.host
    if args.port is not None:
        updates["port"] = args.port
    if updates:
        config = type(config).model_validate({**config.model_dump(), **updates})
    state = ModbusState(config, str(args.config))
    if args.host:
        await state.connect()

    server = None
    server_task = None
    if not args.no_web:
        addresses = web_bind_addresses(args.web_host)
        sockets = listening_sockets(addresses, args.web_port)
        print(f"Web UI listening on {', '.join(addresses)}:{args.web_port}", flush=True)
        uv_config = uvicorn.Config(create_app(state), host="127.0.0.1", port=args.web_port, log_level="warning", access_log=False)
        server = uvicorn.Server(uv_config)
        server_task = asyncio.create_task(server.serve(sockets=sockets), name="web-server")
        # Wait briefly for bind errors to surface while keeping one event loop.
        await asyncio.sleep(0.15)
        if server_task.done():
            await server_task
    try:
        await run_live(state)
    finally:
        if server:
            server.should_exit = True
        await state.disconnect()
        if server_task:
            await server_task


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
