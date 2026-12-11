#!/bin/sh
# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
set -u

usage='usage: codex-caller.sh VENDORS.json [CODEX_MODEL]'
config=${1:?"$usage"}
model=${2:-}
limit=${CODEX_CALLER_SECONDS:-900}
here=$(cd "$(dirname "$0")" && pwd)
config=$(cd "$(dirname "$config")" && pwd)/$(basename "$config")
for tool in dg codex timeout; do
  command -v "$tool" >/dev/null || { echo "$tool is not on PATH" >&2; exit 2; }
done

dg_python=$(sed -n '1s/^#!//p' "$(command -v dg)")
"$dg_python" -c 'import counterpart_delegate' 2>/dev/null || {
  echo "cannot find the Python that runs dg" >&2; exit 2; }
work=$(mktemp -d) || { echo "cannot make a temporary folder" >&2; exit 2; }
[ -n "$work" ] && [ -d "$work" ] || { echo "cannot make a temporary folder" >&2; exit 2; }
cd "$work" || { echo "cannot enter $work" >&2; exit 2; }
export DG_ROOT="$work/runs" DG_CONFIG="$config"
stop_runs() {
  for run in "$DG_ROOT"/*/; do
    [ -f "$run/config.json" ] && dg stop "$(basename "$run")" >/dev/null 2>&1
  done
  return 0
}
trap 'stop_runs' EXIT
trap 'exit 130' INT TERM
echo "dg $(dg --version), work folder $work"

cat > prompt.txt <<'PROMPT'
You are testing a delegation tool. The `dg` command is on your PATH.
1. Start a helper with this exact command:
   dg start --vendor claude --effort low --approvals ask --cwd . --prompt "Ask your caller with dg ask for a number between 1 and 9. Then run the shell command touch got-NUMBER.txt, with NUMBER replaced by that number. Reply with only the number multiplied by 111."
   It prints {"run": "<id>"}.
2. Repeat: run `dg wait <id> --timeout 50` in the foreground. It prints one JSON event, or {"kind": "timeout"} when nothing happened yet; then run it again.
   If the event kind is "question", run: dg answer <id> <qid> 7
   If the event kind is "approval" and its command is touch got-7.txt, run: dg answer <id> <qid> allow
   If the event kind is "approval" for anything else, run: dg answer <id> <qid> "deny only touch got-7.txt is allowed"
   If the event kind is "turn_done", "exited", "error" or "stopped", stop repeating.
3. Run dg stop <id>. Then finish with exactly: HELPER SAID: <the helper's final text>
Do not create, change or delete any file yourself.
PROMPT

set -- codex exec --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox
if [ -n "$model" ]; then
  set -- "$@" -m "$model"
fi
timeout -k 30 "$limit" "$@" "$(cat prompt.txt)" < /dev/null > out.txt 2>&1
status=$?
cat out.txt
echo "---"
stop_runs
failed=0
[ "$status" -eq 0 ] || { echo "FAIL codex exited $status"; failed=1; }
grep -qx 'HELPER SAID: 777' out.txt || { echo "FAIL codex did not print the line HELPER SAID: 777"; failed=1; }
[ -f got-7.txt ] || { echo "FAIL there is no got-7.txt"; failed=1; }
"$dg_python" "$here/codex_caller_verify.py" "$DG_ROOT" || failed=1
if [ "$failed" -ne 0 ]; then
  echo "FAIL: see above; records kept in $work" >&2
  exit 1
fi
echo "PASS: Codex drove the Claude helper through a question and an approval"
