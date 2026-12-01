"""A changing sample Modbus TCP server on localhost:5020."""

from __future__ import annotations

import asyncio

from pymodbus.simulator import DataType, SimData, SimDevice
from pymodbus.server import ModbusTcpServer


async def main() -> None:
    tick = 0

    async def changing_values(function_code, start_address, address, count, current_registers, set_values):
        nonlocal tick
        if set_values is not None:
            return None
        tick += 1
        offset = max(0, address - start_address)
        if function_code == 1 and offset < len(current_registers):
            current_registers[offset] = bool(tick % 2)
        elif function_code == 3 and offset < len(current_registers):
            current_registers[offset] = 215 + tick % 15
        elif function_code == 4 and offset < len(current_registers):
            current_registers[offset] = 10125 + tick % 20
        return None

    device = SimDevice(
        id=1,
        simdata=(
            [SimData(0, count=10, values=False, datatype=DataType.BITS)],
            [SimData(0, count=10, values=False, datatype=DataType.BITS)],
            [SimData(0, count=10, values=0, datatype=DataType.REGISTERS)],
            [SimData(0, count=10, values=0, datatype=DataType.REGISTERS)],
        ),
        action=changing_values,
    )
    server = ModbusTcpServer(device, address=("127.0.0.1", 5020))
    try:
        print("Modbus simulator listening on 127.0.0.1:5020 (device ID 1)", flush=True)
        await server.serve_forever()
    finally:
        await server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
