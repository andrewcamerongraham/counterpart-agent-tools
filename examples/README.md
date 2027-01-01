<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Read a pinned standards release offline

Use this example to inspect the general engineering guide and the Ruff, ty,
Clippy and rustfmt settings before adopting them. It requires Python 3.14,
Git and a local clone containing the reviewed release tag and its objects.
It installs nothing and runs no checks from the release.

Record the tag and its full commit ID together when reviewing a release.
Use those recorded values on each run. Resolving a new pin from the tag at
startup would let a moved tag silently change the rules.

From the Agent Tools root, set the three variables below to your local clone
directory, reviewed tag and reviewed commit ID. Choose a fresh destination
outside the consumer checkout.

```sh
work=$(mktemp -d)
python3.14 examples/read_standards.py "$clone" "$tag" "$commit" "$work/standards"
```

Use the output only after a successful exit. A missing tag, a different
commit or a missing input stops the example before it creates the destination.
An existing destination is never reused. Discard the temporary directory
after inspection. The consumer decides which settings to enable.

To try this before a release exists, run the offline tests. They create
temporary tags without changing your clone.

```sh
uv run --locked --offline pytest -q tests/test_standards_consumer.py
```
