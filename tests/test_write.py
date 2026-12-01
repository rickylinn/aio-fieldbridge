import asyncio

from modbus_client.client import ModbusState, encode_registers
from modbus_client.config import AppConfig, PointConfig


class FakeResponse:
    def isError(self):
        return False


class FakeClient:
    connected = True

    def __init__(self):
        self.calls = []

    async def write_register(self, address, value, *, device_id):
        self.calls.append(("register", address, value, device_id))
        return FakeResponse()

    async def write_registers(self, address, values, *, device_id):
        self.calls.append(("registers", address, values, device_id))
        return FakeResponse()

    async def write_coil(self, address, value, *, device_id):
        self.calls.append(("coil", address, value, device_id))
        return FakeResponse()


def test_scaled_holding_register_value_encodes_to_raw_word():
    point = PointConfig(name="Temp", register_type="holding register", address=0, count=1, data_type="int16", scale=0.1)
    assert encode_registers(point, -12.3) == [0xFF85]


def test_holding_register_write_uses_configured_address_and_device():
    point = PointConfig(name="Command", register_type="holding register", address=7, count=1, data_type="uint16")
    state = ModbusState(AppConfig(device_id=9, points=[point]), "unused.json")
    state.connection_state = "connected"
    state.client = FakeClient()
    result = asyncio.run(state.write_point("Command", 42))
    assert result["message"] == "Wrote 42 to Command"
    assert state.client.calls == [("register", 7, 42, 9)]


def test_coil_write_requires_and_sends_boolean_value():
    point = PointConfig(name="Run", register_type="coil", address=3, count=1, data_type="bool")
    state = ModbusState(AppConfig(device_id=2, points=[point]), "unused.json")
    state.connection_state = "connected"
    state.client = FakeClient()
    asyncio.run(state.write_point("Run", True))
    assert state.client.calls == [("coil", 3, True, 2)]
