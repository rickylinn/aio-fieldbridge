import struct

from modbus_client.client import decode_value
from modbus_client.config import PointConfig


def point(data_type, **kwargs):
    return PointConfig(name="x", address=0, count=2 if data_type in {"int32", "uint32", "float32"} else 1, data_type=data_type, **kwargs)


def test_decode_signed_and_scaled_16_bit():
    assert decode_value(point("int16", scale=0.1), [0xFF9C]) == -10.0


def test_decode_32_bit_big_endian():
    assert decode_value(point("uint32"), [0x1234, 0x5678]) == 0x12345678


def test_decode_float32_with_little_word_order():
    packed = struct.pack(">f", 12.5)
    words = [int.from_bytes(packed[2:], "big"), int.from_bytes(packed[:2], "big")]
    assert decode_value(point("float32", word_order="little"), words) == 12.5


def test_decode_little_endian_bytes():
    assert decode_value(point("uint16", byte_order="little"), [0x3412]) == 0x1234


def test_decode_bool():
    assert decode_value(point("bool", register_type="coil"), [True]) is True
