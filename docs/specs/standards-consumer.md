<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Proposal for adopting one shared rule

Start with a test that launches a server. An implementer needs to know who
stops its workers. A reviewer needs the same requirement, including what to
check if setup fails. The consuming repository also knows which fixtures own
its temporary files. Preserve both kinds of information.

## Try the boundary before deleting anything

Use the [snapshot trial](standards-snapshot.md) in the same shell. The example
below prints the full rule from that snapshot. It fails if the heading goes
missing or becomes ambiguous. This short example assumes the guide's current
layout. In production use the consumer's existing Markdown renderer.

```bash
awk '
    /^#{1,3} / { selected = 0 }
    $0 == "### Clean up every resource and process a test starts" {
        selected = 1
        matches++
    }
    selected { passage = passage $0 ORS }
    END {
        if (matches != 1) exit 1
        printf "%s", passage
    }
' "$snapshot/docs/standards/engineering/GENERAL.md"
```

For this case, keep a local instruction such as “Release the shared directory
after its last worker finishes. Retain only failed cases when debugging is
enabled.” Keep the local fixture names, exceptions and links to incident
history available to the people maintaining those fixtures.

## Where each decision belongs

| Owner | Responsibility |
| --- | --- |
| Agent Tools | Maintain the rule, rationale, example and shared settings. |
| Consumer | Pin the revision, select applicable sections, maintain local policy and decide which checks block a merge. |
| Consumer's runner | Render once per run, check the selected passages, save the ordered text and supply it to both roles. |

Use the existing document loader. During setup, resolve the selected rule
from the pinned guide and combine it with the local supplement in a temporary
document. Replace the old section in the runner's input for the trial. Leave
the rest of the declared documents in order. A link alone cannot supply the
rule to a runner that reads only local documents.

## Evidence required before removing the local copy

1. Map each old requirement to shared wording or a retained local instruction.
   Resolve conflicts explicitly. Keep the old entry point for readers and
   check incoming links, including references outside the runner.
2. Compare the actual inputs sent to the implementer and reviewer. Each must
   contain the full selected passage exactly once and the local exception.
   Check that unrelated sections survive. Count maintained words separately
   from words sent to each role.
3. Interrupt the run, change the selected revision and resume offline. The
   saved input must remain identical. A fresh run must use the new selection
   and fail before work starts if a required passage is missing, ambiguous
   or inconsistent with its recorded digest.
4. Exercise a launcher that exits before its workers. Force setup failure and
   timeout separately. Verify that all workers exit before directory removal.
   Confirm that review catches a deliberately omitted cleanup step.
5. Only then remove duplicate wording. Keep unique explanations accessible.
   Restore the previous pin and local text together if coverage regresses.

Stage linting separately. Run current and proposed settings with the same
tool version on the same file list. Preserve existing checks, classify new
findings and agree which ones should block changes before switching defaults.
