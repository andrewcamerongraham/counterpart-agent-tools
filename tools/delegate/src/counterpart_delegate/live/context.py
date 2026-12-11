# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Per-check settings, configuration files and the scenario context."""

import json
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from counterpart_delegate.live.client import Dg, Event
from counterpart_delegate.live.results import Json, Result

EFFORT = "low"
PRESET = "tiny"
RETENTION_DAYS = 30


class Vendor(StrEnum):
    """A vendor CLI that `dg` drives."""

    CLAUDE = "claude"
    CODEX = "codex"
    OPENCODE = "opencode"


DEFAULT_MODELS: dict[Vendor, str] = {
    Vendor.CLAUDE: "sonnet",
    Vendor.CODEX: "gpt-6.1-sol",
    Vendor.OPENCODE: "openai/gpt-6.1-sol",
}

NESTED_CHILD: dict[Vendor, Vendor] = {
    Vendor.CLAUDE: Vendor.CODEX,
    Vendor.CODEX: Vendor.OPENCODE,
    Vendor.OPENCODE: Vendor.CLAUDE,
}


@dataclass(frozen=True, slots=True)
class Settings:
    """What the operator supplies: vendor launch settings and the models to use."""

    vendors: dict[str, Json]
    models: dict[Vendor, str]

    def config(self, preset_vendor: Vendor, **extra: Json) -> dict[str, Json]:
        """Return a `dg` configuration: the operator's vendor block plus extra keys.

        A `vendors` entry in `extra` is merged into the operator's block per vendor.
        """
        vendors: dict[str, Json] = {k: _copy(v) for k, v in self.vendors.items()}
        for key, value in extra.items():
            if key == "vendors" and isinstance(value, dict):
                for name, override in value.items():
                    merged = _object(vendors.get(name))
                    merged.update(_object(override))
                    vendors[name] = merged
        preset: dict[str, Json] = {
            "vendor": str(preset_vendor),
            "model": self.models[preset_vendor],
            "effort": EFFORT,
        }
        config: dict[str, Json] = {
            "presets": {PRESET: preset},
            "vendors": vendors,
            "retention_days": RETENTION_DAYS,
        }
        config.update({k: v for k, v in extra.items() if k != "vendors"})
        return config


def _object(value: Json) -> dict[str, Json]:
    return dict(value) if isinstance(value, dict) else {}


def _copy(value: Json) -> Json:
    copied: Json = json.loads(json.dumps(value))
    return copied


def load_settings(path: Path | None, models: dict[Vendor, str]) -> Settings:
    """Read the operator's vendor block from a JSON file.

    The file holds a `vendors` object in `dg`'s configuration format, for example
    an OpenCode executable or the command that reads a Claude token.

    Args:
        path: The file, or None for no vendor settings.
        models: Model overrides by vendor; the rest use the defaults.

    Returns:
        The settings.

    Raises:
        ValueError: The file is not a JSON object with an object `vendors` field.
    """
    chosen = {**DEFAULT_MODELS, **models}
    if path is None:
        return Settings({}, chosen)
    loaded: Json = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or not isinstance(loaded.get("vendors", {}), dict):
        raise ValueError(f"{path}: expected an object with an object `vendors` field")
    return Settings(_object(loaded.get("vendors", {})), chosen)


type Answerer = Callable[[Event], str | None]


def no_answer(_event: Event) -> str | None:
    """Answer no request."""
    return None


@dataclass(slots=True)
class Context:
    """Everything one scenario needs, plus the results it reports."""

    dg: Dg
    vendor: Vendor
    settings: Settings
    work: Path
    results: list[Result] = field(default_factory=list)

    @property
    def model(self) -> str:
        """Return the model for this context's vendor."""
        return self.settings.models[self.vendor]

    def write_config(self, name: str, **extra: Json) -> Path:
        """Write a `dg` configuration for this vendor and return its path."""
        path = self.work / "config" / f"{name}-{self.vendor}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        config = self.settings.config(self.vendor, **extra)
        path.write_text(json.dumps(config, indent=1), encoding="utf-8")
        return path

    def report(self, scenario: str, ok: bool, **detail: Json) -> None:
        """Record one scenario's result and print it as one JSON line."""
        result = Result(scenario, ok, {"vendor": str(self.vendor), **detail})
        self.results.append(result)
        sys.stdout.write(json.dumps(result.to_json()) + "\n")
        sys.stdout.flush()

    def workdir(self, name: str) -> Path:
        """Return a fresh, empty work folder for one scenario."""
        path = self.work / "work" / f"{self.vendor}-{name}"
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True)
        return path

    def start(
        self, prompt: str, cwd: Path, *extra: str, config: Path | None = None
    ) -> str:
        """Start a run on this context's vendor and model."""
        return self.dg.start(
            "--vendor",
            str(self.vendor),
            "--model",
            self.model,
            "--effort",
            EFFORT,
            "--cwd",
            str(cwd),
            "--prompt",
            prompt,
            *extra,
            config=config,
        )

    def until_end(
        self, run: str, timeout: float, answer: Answerer = no_answer
    ) -> tuple[Event, list[str]]:
        """Wait until a turn or the run ends, answering requests on the way.

        Args:
            run: The run to wait on.
            timeout: The limit in seconds for each wait.
            answer: Returns the answer to a question or approval, or None.

        Returns:
            The terminal event and the kinds of every event seen.
        """
        kinds: list[str] = []
        while True:
            event = self.dg.wait(run, timeout)
            kinds.append(event.kind)
            if event.terminal:
                return event, kinds
            if event.kind in {"question", "approval"}:
                reply = answer(event)
                if reply is not None:
                    self.dg.answer(run, event.qid, reply)
