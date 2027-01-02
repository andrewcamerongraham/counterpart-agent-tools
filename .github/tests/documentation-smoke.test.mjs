// SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
// SPDX-License-Identifier: MPL-2.0

import assert from "node:assert/strict";
import test from "node:test";
import { recordSmoke } from "../scripts/documentation-smoke.mjs";

const base = "a".repeat(40);
const head = "b".repeat(40);
const repo = "example/tools";
const event = { repo, base, head, number: 7, url: "https://github.com/example/tools/actions/runs/3" };
const doc = { filename: "SECURITY.md", status: "modified" };

/**
 * Test double:
 * Kind: fake
 * Replaces: GitHub REST responses and job summary
 * Reason: offline tests must never publish statuses
 * Real behaviour: the workflow decides whether and where to publish
 * Limitation: does not exercise hosted permissions or event delivery
 */
function github(files = [doc]) {
  const pr = {
    state: "open", changed_files: files.length,
    base: { ref: "main", sha: base },
    head: { sha: head, repo: { full_name: repo } },
  };
  const state = {
    pr, branch: base, statuses: [], reports: [], writes: [],
    comparison: { status: "ahead", merge_base_commit: { sha: base }, files },
  };
  async function request(path, body) {
    if (body) {
      state.writes.push({ path, body });
      return;
    }
    switch (path) {
      case "pulls/7": return structuredClone(pr);
      case "branches/main": return { commit: { sha: state.branch } };
      case "compare/" + base + "..." + head:
        state.afterComparison?.();
        return state.comparison;
      case "commits/" + head + "/statuses?per_page=100": return state.statuses;
      default: assert.fail("Unexpected GitHub request " + path);
    }
  }
  state.run = () => recordSmoke(event, request, text => state.reports.push(text));
  return state;
}

test("one linked non-release result for the exact documentation head", async () => {
  const api = github([
    doc, { filename: "docs/guide/setup.md", status: "added" },
    { filename: "tools/search/README.md", status: "renamed", previous_filename: "README.md" },
    { filename: "docs/obsolete.md", status: "removed" },
  ]);
  api.statuses = [{ context: "build", state: "success" }];
  await api.run();
  assert.equal(api.writes.length, 1);
  const { path, body } = api.writes[0];
  assert.equal(path, "statuses/" + head);
  assert.equal(body.context, "release-smoke");
  assert.equal(body.state, "success");
  assert.equal(body.target_url, event.url);
  assert.match(body.description, /not applicable/i);
  assert.equal(api.reports.length, 1);
  for (const value of [base, head, "main", "non-release", new Date().toISOString().slice(0, 10)]) {
    assert.ok(api.reports[0].includes(value), value);
  }
});

for (const [reason, files] of Object.entries({
  empty: [],
  mixed: [doc, { filename: "tools/search/main.py", status: "modified" }],
  manifest: [{ filename: ".release-please-manifest.json", status: "modified" }],
  workflow: [{ filename: ".github/workflows/test.md", status: "added" }],
  other: [{ filename: "tools/search/notes.md", status: "added" }],
  traversal: [{ filename: "docs/../code.md", status: "added" }],
  "rename from code": [{ ...doc, status: "renamed", previous_filename: "lib.py" }],
  "rename to code": [{ filename: "lib.py", status: "renamed", previous_filename: "README.md" }],
  "missing rename source": [{ ...doc, status: "renamed" }],
  "unknown change": [{ ...doc, status: "unknown" }],
  duplicate: [doc, doc],
})) {
  test("no exemption for " + reason, async () => {
    const api = github(files);
    await api.run();
    assert.deepEqual(api.writes, []);
  });
}

for (const [reason, change] of Object.entries({
  closed: api => api.pr.state = "closed",
  fork: api => api.pr.head.repo.full_name = "fork/tools",
  retargeted: api => api.pr.base.ref = "other",
  "stale event": api => api.pr.head.sha = base,
  "stale base": api => api.branch = head,
  "unrelated histories": api => api.comparison.merge_base_commit.sha = head,
  diverged: api => api.comparison.status = "diverged",
  truncated: api => api.pr.changed_files = 301,
  "missing files": api => delete api.comparison.files,
  "new head during review": api => api.afterComparison = () => api.pr.head.sha = base,
  "new base during review": api => api.afterComparison = () => api.branch = head,
  "closed during review": api => api.afterComparison = () => api.pr.state = "closed",
})) {
  test("no exemption when " + reason, async () => {
    const api = github();
    change(api);
    await api.run();
    assert.deepEqual(api.writes, []);
  });
}

for (const state of ["pending", "failure", "error", "success"]) {
  test("preserves existing release-smoke " + state, async () => {
    const api = github();
    api.statuses = [{ context: "Release-Smoke", state }];
    await api.run();
    assert.deepEqual(api.writes, []);
  });
}
