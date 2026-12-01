"""Hardware inventory (V1.7). Items never control hardware: this is an inventory."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, Note, Short, Tags, Title, drop_sql, entity_table_sql

M = "hardware"
CATEGORIES = ("sbc", "microcontroller", "gpu", "lidar", "camera", "imu", "gps", "motor", "motor_driver", "battery", "power_supply",
              "comm_module", "mechanical", "sensor_other", "cable_connector", "other")
CATEGORY_TR = {"sbc": "Tek kartlı bilgisayar", "microcontroller": "Mikrodenetleyici", "gpu": "GPU / hızlandırıcı", "lidar": "LiDAR",
               "camera": "Kamera", "imu": "IMU", "gps": "GPS/GNSS", "motor": "Motor", "motor_driver": "Motor sürücü", "battery": "Batarya",
               "power_supply": "Güç kaynağı", "comm_module": "Haberleşme modülü", "mechanical": "Mekanik parça", "sensor_other": "Diğer sensör",
               "cable_connector": "Kablo/konnektör", "other": "Diğer"}


class Item(Base):
    title: Title  # name
    category: Literal[CATEGORIES] = "other"  # type: ignore[valid-type]
    manufacturer: Short = ""
    model: Short = ""
    quantity: int = Field(1, ge=0, le=100000)
    specs: dict = Field(default_factory=dict)  # free-form key -> value (e.g. "range_m": 12)
    voltage_min_v: float | None = Field(None, ge=0, le=1000)
    voltage_max_v: float | None = Field(None, ge=0, le=1000)
    logic_v: float | None = Field(None, ge=0, le=24)
    current_a: float | None = Field(None, ge=0, le=1000)
    interfaces: Tags = Field(default_factory=list)  # USB, UART, I2C, SPI, CAN, Ethernet, PWM, GPIO
    dimensions_mm: Short = ""
    weight_g: float | None = Field(None, ge=0, le=1e7)
    unit_cost: float | None = Field(None, ge=0, le=1e9)
    currency: Literal["TRY", "USD", "EUR", "GBP"] = "TRY"
    status: Literal["available", "in_use", "broken", "ordered", "retired"] = "available"
    location: Short = ""
    datasheet: Short = ""  # file name or URL as text (never fetched)
    datasheet_doc_id: int | None = None  # V1 knowledge document (searchable)
    projects: Tags = Field(default_factory=list)
    known_issues: Note = ""


ENTITIES = [EntitySpec(M, "item", "hw_items", Item, label="Malzeme", order_by="json_extract(data,'$.category'), title",
                       search_fields=("manufacturer", "model", "category", "known_issues", "interfaces", "projects"),
                       list_columns=("category", "manufacturer", "model", "quantity", "status", "unit_cost"))]
MIGRATIONS = [Migration(1, "hardware", up=entity_table_sql("hw_items"), down=drop_sql("hw_items"))]
