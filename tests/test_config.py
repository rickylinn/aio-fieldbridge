import pytest
from pydantic import ValidationError

from modbus_client.config import AppConfig, PointConfig


def test_default_config_has_sensible_points():
    config = AppConfig()
    assert config.port == 502
    assert config.points


def test_port_is_validated():
    with pytest.raises(ValidationError):
        AppConfig(port=65536)


def test_multi_register_width_must_match():
    with pytest.raises(ValidationError, match="requires count=2"):
        PointConfig(name="bad", address=0, count=1, data_type="float32")


def test_bit_points_require_bool():
    with pytest.raises(ValidationError, match="must use bool"):
        PointConfig(name="bad", register_type="coil", address=0, count=1, data_type="uint16")


def test_scale_cannot_be_zero():
    with pytest.raises(ValidationError, match="Scale factor cannot be zero"):
        PointConfig(name="bad", address=0, count=1, scale=0)


def test_host_may_be_ip_or_hostname_but_not_invalid_text():
    assert AppConfig(host="127.0.0.1").host == "127.0.0.1"
    assert AppConfig(host="plc.example.test").host == "plc.example.test"
    with pytest.raises(ValidationError):
        AppConfig(host="not a host")
