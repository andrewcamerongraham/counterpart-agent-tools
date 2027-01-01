# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The user configuration, and where delegate keeps its runs."""

import os
from pathlib import Path
from typing import Literal

import attrs

from counterpart_delegate.jsonv import (
    Json,
    JsonObject,
    loads_object,
    number,
    obj,
    string_map,
    strings,
    text,
)

type Vendor = Literal["claude", "codex", "opencode"]
type Approvals = Literal["allow", "ask"]

VENDORS: tuple[Vendor, ...] = ("claude", "codex", "opencode")
APPROVALS: tuple[Approvals, ...] = ("allow", "ask")
DEFAULT_RETENTION_DAYS = 30.0


class ConfigError(Exception):
    """The user configuration cannot be read."""


def parse_vendor(value: str | None) -> Vendor | None:
    """Return the vendor that the value names, or None."""
    for vendor in VENDORS:
        if value == vendor:
            return vendor
    return None


def parse_approvals(value: str | None) -> Approvals | None:
    """Return the approval mode that the value names, or None."""
    for mode in APPROVALS:
        if value == mode:
            return mode
    return None


def _xdg(variable: str, default: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / default)


def runs_root() -> Path:
    """Return the folder that holds one folder per run."""
    explicit = os.environ.get("DG_ROOT")
    if explicit is not None and explicit != "":
        return Path(explicit)
    return _xdg("XDG_STATE_HOME", ".local/state") / "counterpart-delegate" / "runs"


def config_path() -> Path:
    """Return the path of the user configuration file."""
    explicit = os.environ.get("DG_CONFIG")
    if explicit is not None and explicit != "":
        return Path(explicit)
    base = _xdg("XDG_CONFIG_HOME", ".config")
    return base / "counterpart-delegate" / "config.json"


@attrs.frozen(slots=False)
class Preset:
    """A named set of start options."""

    vendor: Vendor | None = None
    model: str | None = None
    effort: str | None = None
    approvals: Approvals | None = None
    idle_notice_seconds: float | None = None


@attrs.frozen(slots=False)
class VendorSettings:
    """How to launch one vendor's executable."""

    executable: str | None = None
    env: dict[str, str] = attrs.field(factory=dict)
    env_commands: dict[str, list[str]] = attrs.field(factory=dict)
    start_timeout: float | None = None


@attrs.frozen(slots=False)
class Settings:
    """The whole user configuration."""

    presets: dict[str, Preset] = attrs.field(factory=dict)
    admission_command: list[str] = attrs.field(factory=list)
    retention_days: float = DEFAULT_RETENTION_DAYS
    approval_timeout: float | None = None
    idle_notice_seconds: float | None = None
    vendors: dict[str, VendorSettings] = attrs.field(factory=dict)

    def vendor(self, name: str) -> VendorSettings:
        """Return the launch settings for one vendor."""
        return self.vendors.get(name, VendorSettings())


def _preset(value: Json) -> Preset:
    raw = obj(value)
    return Preset(
        vendor=parse_vendor(text(raw.get("vendor"))),
        model=text(raw.get("model")),
        effort=text(raw.get("effort")),
        approvals=parse_approvals(text(raw.get("approvals"))),
        idle_notice_seconds=number(raw.get("idle_notice_seconds")),
    )


def _vendor_settings(value: Json) -> VendorSettings:
    raw = obj(value)
    return VendorSettings(
        executable=text(raw.get("executable")),
        env=string_map(raw.get("env")),
        env_commands={
            name: strings(argv) for name, argv in obj(raw.get("env_commands")).items()
        },
        start_timeout=number(raw.get("start_timeout")),
    )


def parse_settings(raw: JsonObject) -> Settings:
    """Read settings from a parsed configuration object."""
    retention = number(raw.get("retention_days"))
    return Settings(
        presets={name: _preset(v) for name, v in obj(raw.get("presets")).items()},
        admission_command=strings(raw.get("admission_command")),
        retention_days=DEFAULT_RETENTION_DAYS if retention is None else retention,
        approval_timeout=number(raw.get("approval_timeout")),
        idle_notice_seconds=number(raw.get("idle_notice_seconds")),
        vendors={
            name: _vendor_settings(v) for name, v in obj(raw.get("vendors")).items()
        },
    )


def load_settings() -> Settings:
    """Read the user configuration; a missing file means the defaults.

    Raises:
        ConfigError: The file exists but is not a JSON object.
    """
    path = config_path()
    try:
        raw = loads_object(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except ValueError as exc:
        msg = f"config {path} is not valid JSON: {exc}"
        raise ConfigError(msg) from exc
    return parse_settings(raw)
