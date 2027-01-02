#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Supply the vectors configured by the ticket search provider fixture."""

import json
import sys

if __name__ == "__main__":
    request = json.load(sys.stdin)
    vectors = [[1, 1] if q == "repair" else [1, 0] for q in request["queries"]]
    vectors.extend(
        [1, 1] if "automobile" in doc else [0, 1] if "garage" in doc else [-1, 0]
        for doc in request["documents"]
    )
    json.dump(vectors, sys.stdout)
