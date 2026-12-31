"""Pydantic API schemas for CamUP."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

FolderTemplate = Literal["{camera}/{date}", "{date}/{camera}", "{camera}", "{date}"]
WindowBackdropMaterial = Literal["mica", "mica_alt", "acrylic", "solid"]
WindowThemeMode = Literal["dark", "light"]
WindowControlAction = Literal[
    "minimize",
    "toggle_maximize",
    "close",
    "drag",
    "resize_top",
    "resize_top_left",
    "resize_top_right",
]


class DestinationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    provider: str = Field(min_length=1, max_length=32)
    remote_name: str | None = Field(default=None, max_length=40)
    target_path: str = Field(default="CamUP", max_length=400)
    enabled: bool = True
    params: dict[str, str] = Field(default_factory=dict)
    create_rclone_remote: bool = False


class DestinationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    target_path: str | None = Field(default=None, max_length=400)
    enabled: bool | None = None


class FolderIngestRequest(BaseModel):
    folder_path: str = Field(min_length=1, max_length=500)
    camera_type: str | None = None
    label: str | None = Field(default=None, max_length=80)
    start_backup: bool = True


class SettingsUpdate(BaseModel):
    auto_backup_enabled: bool | None = None
    folder_template: FolderTemplate | None = None
    include_proxies: bool | None = None
    include_telemetry_raw: bool | None = None
    rclone_transfers: int | None = Field(default=None, ge=1, le=16)
    bandwidth_limit_mbps: int | None = Field(default=None, ge=0, le=10000)
    ignored_volumes: list[str] | None = None
    custom_camera_rules: list[dict[str, Any]] | None = None
    auto_check_updates: bool | None = None


class AutostartUpdate(BaseModel):
    enabled: bool


class CloudTransferRequest(BaseModel):
    destination_id: str | None = None
    region: str = "auto"
    layout: Literal["Flat", "ByMediaId"] = "Flat"
    target_folder: str | None = Field(default=None, max_length=400)
    dry_run: bool = False


class WindowAppearanceUpdate(BaseModel):
    theme: WindowThemeMode = "dark"
    material: WindowBackdropMaterial = "mica"


class WindowControlRequest(BaseModel):
    action: WindowControlAction


class UpdateInstallRequest(BaseModel):
    install: bool = True
