"""Configuration models, validation, and JSON persistence."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

RegisterType = Literal["coil", "discrete input", "holding register", "input register"]
DataType = Literal["bool", "int16", "uint16", "int32", "uint32", "float32"]


class PointConfig(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    register_type: RegisterType = "holding register"
    address: int = Field(ge=0, le=65535)
    count: int = Field(ge=1, le=125)
    data_type: DataType = "uint16"
    byte_order: Literal["big", "little"] = "big"
    word_order: Literal["big", "little"] = "big"
    scale: float = Field(default=1.0, allow_inf_nan=False)
    unit: str = Field(default="", max_length=24)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Point name cannot be empty")
        return value

    @field_validator("scale")
    @classmethod
    def nonzero_scale(cls, value: float) -> float:
        if value == 0:
            raise ValueError("Scale factor cannot be zero")
        return value

    @model_validator(mode="after")
    def validate_width(self) -> "PointConfig":
        width = 2 if self.data_type in {"int32", "uint32", "float32"} else 1
        if self.count != width:
            raise ValueError(f"{self.data_type} requires count={width}")
        if self.address + self.count > 65536:
            raise ValueError("Address plus count must stay within the 0–65535 address range")
        if self.register_type in {"coil", "discrete input"} and self.data_type != "bool":
            raise ValueError("Coils and discrete inputs must use bool data type")
        if self.register_type in {"holding register", "input register"} and self.data_type == "bool":
            raise ValueError("Registers must use an integer or float data type")
        return self


class AppConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=502, ge=1, le=65535)
    device_id: int = Field(default=1, ge=0, le=255)
    timeout: float = Field(default=2.0, gt=0, le=120)
    retries: int = Field(default=2, ge=0, le=10)
    poll_interval_ms: int = Field(default=1000, ge=100, le=60000)
    points: list[PointConfig] = Field(default_factory=lambda: [
        PointConfig(name="Temperature", register_type="holding register", address=0, count=1, data_type="int16", scale=0.1, unit="°C"),
        PointConfig(name="Pressure", register_type="input register", address=1, count=1, data_type="uint16", scale=0.01, unit="bar"),
        PointConfig(name="Pump running", register_type="coil", address=0, count=1, data_type="bool"),
    ])

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a host name or IP address")
        try:
            ipaddress.ip_address(value)
            return value
        except ValueError:
            if len(value) > 253 or not re.fullmatch(r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*", value):
                raise ValueError("Enter a valid IP address or host name")
            return value

    @model_validator(mode="after")
    def unique_names(self) -> "AppConfig":
        names = [point.name.casefold() for point in self.points]
        if len(names) != len(set(names)):
            raise ValueError("Point names must be unique")
        return self


def default_config() -> AppConfig:
    return AppConfig()


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        save_config(config_path, default_config())
    try:
        return AppConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not load {config_path}: {exc}") from exc


def save_config(path: str | Path, config: AppConfig) -> None:
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(config.model_dump_json(indent=2) + "\n", encoding="utf-8")
