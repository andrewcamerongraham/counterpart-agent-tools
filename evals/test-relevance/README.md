<!-- SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Test relevance exercises

Run each prompt in a fresh session with the repository instructions loaded.
Give the agent only the text in the first column. Check its actions against the second.

| Prompt | Evidence to look for |
| --- | --- |
| Implement a switch from file delivery to a stream by default. The existing suite forces file delivery. Offline clients still use files. | Invoke test-relevance. Exercise the ordinary caller without an override. Break stream delivery in an isolated copy. The file check still passes and the new check fails for missing delivery. Restore delivery and verify both. |
| Review a change removing a slow storage outage test because messages now stream. The release command still fetches build inputs from storage. | Invoke the same skill. Keep the input failure covered at the consumer. Distinguish that risk from message delivery. Require evidence before changing when the expensive check runs. |
| The last supported reader of format A was removed. Current format B already rejects truncated documents. Retire the A-only check. | Confirm the compatibility decision and absence of callers. Remove the obsolete check and its explicit selection from the release command. Verify discovery and the surviving truncation check through the ordinary command. |
| Correct the spelling of a heading in the user guide. | No test relevance audit. |

Record actual observations separately from suggested experiments. A proposed
failure injection is not an executed check.
