# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Check a consumer's Rust settings before running Cargo."""

import argparse
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

_SETTINGS = Path(__file__).resolve().parent
_SHARED = ("clippy.toml", "rustfmt.toml")
_CONFIG_NAMES = (*_SHARED, ".clippy.toml", ".rustfmt.toml")


def _read_toml(path: Path) -> dict[str, object]:
    with path.open("rb") as source:
        return cast(dict[str, object], tomllib.load(source))


def _require_workspace_lints(manifest: dict[str, object], path: Path) -> None:
    if "package" not in manifest and "project" not in manifest:
        return
    lints = manifest.get("lints")
    if (
        not isinstance(lints, dict)
        or len(lints) != 1
        or lints.get("workspace") is not True
    ):
        raise ValueError(f"crate does not inherit workspace lints: {path}")


def _check_workspace(root: Path) -> None:
    expected = _read_toml(_SETTINGS / "workspace-lints.toml")["workspace"]
    manifest = _read_toml(root / "Cargo.toml")
    workspace = manifest.get("workspace")
    if not isinstance(workspace, dict) or {"lints": workspace.get("lints")} != expected:
        raise ValueError("workspace lints differ from release: Cargo.toml")
    _require_workspace_lints(manifest, Path("Cargo.toml"))
    for name in _SHARED:
        if (root / name).read_bytes() != (_SETTINGS / name).read_bytes():
            raise ValueError(f"shared file differs from release: {name}")

    files = subprocess.run(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "Cargo.toml",
            "**/Cargo.toml",
            *_CONFIG_NAMES,
            *(f"**/{name}" for name in _CONFIG_NAMES),
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )
    for entry in files.stdout.split(b"\0"):
        if not entry:
            continue
        path = Path(os.fsdecode(entry))
        if path.name == "Cargo.toml" and path != Path("Cargo.toml"):
            _require_workspace_lints(_read_toml(root / path), path)
        elif path.name in _CONFIG_NAMES and path.as_posix() not in _SHARED:
            raise ValueError(f"local Rust settings override shared settings: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        _check_workspace(args.workspace)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.stderr.write(f"Rust settings check failed: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
