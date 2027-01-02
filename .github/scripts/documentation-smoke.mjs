// SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
// SPDX-License-Identifier: MPL-2.0

class NotImplementedError extends Error {}
export async function recordSmoke(event, request, report) {
  throw new NotImplementedError("Documentation status not implemented");
}
