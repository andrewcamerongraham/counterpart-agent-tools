#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Capture the host invocation for the launch tests."""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
text = Path(args[1]).read_text() if args[0] == "--append-system-prompt-file" else ""
if Path(sys.argv[0]).name == "opencode":
    config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
    text = Path(config["instructions"][-1]).read_text()
    args = [args[0], config, *args[1:]]
sys.stdout.write(json.dumps([args, text]))
sys.exit(7)
