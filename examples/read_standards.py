# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Read guidance and settings from a local release without activating them."""

import argparse
import os
import subprocess
from pathlib import Path

_INPUTS = (
    "docs/standards/engineering/GENERAL.md",
    "config/python/ruff.toml",
    "config/python/ty.toml",
    "config/rust/clippy.toml",
    "config/rust/rustfmt.toml",
)


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "-C", repo, "--no-replace-objects", *args],
        env={
            "PATH": os.pathsep.join(os.get_exec_path()),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": str(repo.resolve().parent),
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_NO_LAZY_FETCH": "1",
        },
        stderr=subprocess.DEVNULL,
    )


def _read_release(repo: Path, tag: str, pin: str) -> dict[str, bytes]:
    ref = f"refs/tags/{tag}"
    try:
        _git(repo, "check-ref-format", ref)
        commit = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            f"tag unavailable: check the local release tag {tag!r}"
        ) from error
    if commit.decode().strip() != pin:
        raise SystemExit("pin mismatch: check the reviewed full commit ID for this tag")

    files: dict[str, bytes] = {}
    for name in _INPUTS:
        try:
            files[name] = _git(repo, "cat-file", "blob", f"{pin}:{name}")
        except subprocess.CalledProcessError as error:
            raise SystemExit(
                f"cannot read {name} from {tag}, check the release contents"
            ) from error
    return files


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    files = _read_release(args.repository, args.tag, args.commit)
    destination = Path(args.destination)
    destination.mkdir()
    for name, content in files.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


if __name__ == "__main__":
    _main()
