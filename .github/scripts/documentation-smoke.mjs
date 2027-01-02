// SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
// SPDX-License-Identifier: MPL-2.0

import { appendFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

function documentation(path) {
  if (typeof path !== "string" || /[\\\x00-\x1f]/.test(path)) return false;
  const parts = path.split("/");
  if (parts.some(part => !part || part.startsWith("."))) return false;
  const markdown = path.endsWith(".md");
  return (markdown && (parts.length === 1 || parts[0] === "docs")) ||
    (parts.length === 3 && parts[0] === "tools" && parts[2] === "README.md");
}

function ordinaryChange(file) {
  if (!documentation(file.filename)) return false;
  if (file.status === "renamed") return documentation(file.previous_filename);
  return ["added", "modified", "removed"].includes(file.status) &&
    file.previous_filename === undefined;
}

export async function recordSmoke(event, request, report) {
  const { repo, base, head, number, url } = event;
  async function currentCount() {
    const pr = await request("pulls/" + number);
    if (pr.state !== "open" || pr.base.ref !== "main" ||
        pr.head.repo?.full_name !== repo || pr.head.sha !== head) return 0;
    const branch = await request("branches/main");
    return branch.commit.sha === base ? pr.changed_files : 0;
  }

  const count = await currentCount();
  if (!Number.isSafeInteger(count) || count <= 0) return;
  const comparison = await request("compare/" + base + "..." + head);
  const files = comparison.files;
  if (comparison.status !== "ahead" || comparison.merge_base_commit?.sha !== base ||
      !Array.isArray(files) || files.length !== count ||
      new Set(files.map(file => file.filename)).size !== count ||
      !files.every(ordinaryChange)) return;

  if (await currentCount() !== count) return;
  const statuses = await request("commits/" + head + "/statuses?per_page=100");
  if (statuses.some(item => item.context.toLowerCase() === "release-smoke")) return;

  report([
    "### Release smoke review · " + new Date().toISOString(),
    "Not applicable. Documentation only, non-release. No components require live tests.",
    "- Base branch main at " + base,
    "- PR #" + number + " at " + head,
    "- Changed documentation files: " + count,
    "Recheck both revisions before merging.",
    "",
  ].join("\n"));
  await request("statuses/" + head, {
    context: "release-smoke", state: "success", target_url: url,
    description: "Not applicable. Documentation only, no release or adapter changes.",
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const env = process.env;
  const repo = env.GITHUB_REPOSITORY;
  const event = {
    repo, base: env.GITHUB_SHA, head: env.PR_HEAD, number: env.PR_NUMBER,
    url: env.GITHUB_SERVER_URL + "/" + repo + "/actions/runs/" +
      env.GITHUB_RUN_ID + "/attempts/" + env.GITHUB_RUN_ATTEMPT,
  };
  async function request(path, body) {
    const response = await fetch(env.GITHUB_API_URL + "/repos/" + repo + "/" + path, {
      method: body ? "POST" : "GET", redirect: "error",
      headers: {
        Authorization: "Bearer " + env.GITHUB_TOKEN,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error("GitHub returned " + response.status + " for " + path);
    if (path.endsWith("/statuses?per_page=100") && response.headers.get("link")?.includes('rel="next"')) {
      throw new Error("Incomplete status history. Review release smoke manually.");
    }
    return response.json();
  }
  await recordSmoke(event, request, text => appendFileSync(env.GITHUB_STEP_SUMMARY, text));
}
