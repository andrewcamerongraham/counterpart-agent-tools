# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""OpenCode as a vendor session: a private `opencode serve` over HTTP.

A run is one OpenCode session. Every message is posted to the session's
inbox as a steer: OpenCode starts working on it when the helper is idle and
hands it to the running work otherwise. A message counts as written once
OpenCode reports it delivered from the inbox, not when the post returns.

The server belongs to this run alone, so every approval and question it
raises, and every model step it reports, is this run's, including those of
the helper's own subagents. Only the session's own work decides when a turn
ends.

`reduce` and the functions beside it are pure: each takes the reducer's state
and returns the new state, the signals, and the requests to send. The session
owns the server and the connection.
"""

import subprocess
import uuid
from functools import partial
from pathlib import Path

import attrs

from counterpart_delegate.jsonv import Json, JsonObject, integer, items, obj, text
from counterpart_delegate.records.events import Usage
from counterpart_delegate.records.restart import refusal
from counterpart_delegate.vendors import tally
from counterpart_delegate.vendors.opencode_server import (
    START_LIMIT,
    ServeTransport,
    serve_argv,
)
from counterpart_delegate.vendors.pipe import (
    Pump,
    Transport,
    TransportFactory,
    VendorStartError,
)
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Checkpoint,
    Decision,
    Deny,
    Opening,
    Progress,
    Prompt,
    Resume,
    Signal,
    Started,
    Timeout,
    TurnEnded,
    VendorRequest,
    Written,
)
from counterpart_delegate.vendors.wording import (
    APPROVAL_OPTIONS,
    CHILD_NOTE,
    NO_ANSWER,
)

TESTED_VERSION = "2.5"
OLDEST_MAJOR = 2
NEWEST_MAJOR = 3
HTTP_TAG = "opencode-http"
OPENING_TAG = "opening"
UNREPORTED_KEY = "opencode_unreported"
ACCOUNTED_KEY = "opencode_accounted"
OK_LOW = 200
OK_HIGH = 300
UNREACHABLE = 0
ANSWER_TRIES = 2
ENDINGS = frozenset(
    {
        "session.execution.succeeded",
        "session.execution.failed",
        "session.execution.interrupted",
    }
)
STEPS = frozenset({"session.step.ended", "session.step.failed"})
USAGE_UPDATED = "session.usage.updated"
CHILD_LIMIT = 1000
SEEN_KEY = "opencode_seen"
ABORTED = "aborted"
READ_ONLY = ("read", "glob", "grep", "list", "question", "todoread", "todowrite")
OWN_COMMANDS = ("dg ask *", "dg note *")
SHELL = "shell"

type Outgoing = list[tuple[JsonObject, str]]


@attrs.frozen
class Call:
    """A request we sent and are waiting on.

    `kind` says what its reply settles: `session`, `prompt`, `reply`, `wake`,
    `resume` or `other`. `key` is the message or request it is for, and `tag`
    the caller's tag to report written. `sent` is the request itself, kept so
    it can be sent again, and `tries` how often it was sent before.
    """

    kind: str
    key: str = ""
    tag: str = ""
    sent: JsonObject = attrs.field(factory=dict)
    tries: int = 0


@attrs.frozen
class OpenCodeState:
    """What the reducer remembers about the session, its work and requests.

    `posted` maps each message posted but not yet delivered, by its inbox id,
    to its tag; `accepted` holds the ones whose post OpenCode has answered.
    `carrying` is set while the session's work has ended but a posted message
    has not yet been delivered, so the caller's turn goes on.
    """

    pid: int
    cwd: str
    opening: Opening
    nonce: str
    model: JsonObject | None = None
    rules: tuple[JsonObject, ...] = ()
    connected: bool = False
    session: str = ""
    ready: bool = False
    failed: bool = False
    lost: bool = False
    listing: int = 0
    running: bool = False
    carrying: bool = False
    waking: bool = False
    interrupt_wanted: bool = False
    next_call: int = 0
    next_message: int = 0
    calls: dict[int, Call] = attrs.field(factory=dict)
    waiting: tuple[tuple[str, str], ...] = ()
    posted: dict[str, str] = attrs.field(factory=dict)
    accepted: frozenset[str] = frozenset()
    requests: dict[str, JsonObject] = attrs.field(factory=dict)
    reply_id: str = ""
    said: tuple[str, ...] = ()
    error: str = ""
    used: Usage = attrs.field(factory=Usage)
    accounted: Usage = attrs.field(factory=Usage)
    seen: dict[str, Usage] = attrs.field(factory=dict)
    carried: str = ""
    carried_error: str = ""
    carried_written: tuple[str, ...] = ()


type Step = tuple[OpenCodeState, list[Signal], Outgoing]


def _then(first: Step, more: Step) -> Step:
    """Join two steps: `more` was computed from the state `first` returned."""
    return more[0], first[1] + more[1], first[2] + more[2]


def _join(first: str, second: str, between: str) -> str:
    return between.join(part for part in (first, second) if part)


def _http(state: OpenCodeState, method: str, path: str, body: Json, call: Call) -> Step:
    number = state.next_call + 1
    message: JsonObject = {"method": method, "path": path, "body": body, "call": number}
    sent: JsonObject = {"method": method, "path": path, "body": body}
    calls = {**state.calls, number: attrs.evolve(call, sent=sent)}
    return attrs.evolve(state, next_call=number, calls=calls), [], [(message, HTTP_TAG)]


def _path(session: str, rest: str = "") -> str:
    return f"/api/session/{session}{rest}"


def rules(*, ask_approvals: bool) -> tuple[JsonObject, ...]:
    """Return the permission rules the session opens with.

    Without `--approvals ask` everything is allowed. With it, OpenCode asks
    before anything but reading, its own questions and to-do list, and the
    helper's own `dg ask` and `dg note` calls.
    """
    if not ask_approvals:
        return ({"action": "*", "resource": "*", "effect": "allow"},)
    asked: list[JsonObject] = [{"action": "*", "resource": "*", "effect": "ask"}]
    allowed: list[JsonObject] = [
        {"action": action, "resource": "*", "effect": "allow"} for action in READ_ONLY
    ]
    own: list[JsonObject] = [
        {"action": SHELL, "resource": pattern, "effect": "allow"}
        for pattern in OWN_COMMANDS
    ]
    return (*asked, *allowed, *own)


def model_ref(model: str | None, effort: str | None) -> JsonObject | None:
    """Return the session's model, from a `provider/model` name and an effort.

    The effort is the model's variant.

    Raises:
        VendorStartError: The model names no provider, or an effort comes
            without a model.
    """
    if model is None:
        if effort is not None:
            msg = "OpenCode sets an effort only with a model: give --model too"
            raise VendorStartError(msg)
        return None
    provider, _, name = model.partition("/")
    if not provider or not name:
        msg = f"OpenCode models are named provider/model, not {model}"
        raise VendorStartError(msg)
    ref: JsonObject = {"providerID": provider, "id": name}
    if effort is not None:
        ref["variant"] = effort
    return ref


def begin(state: OpenCodeState) -> Step:
    """Open the session once the event stream is connected."""
    state = attrs.evolve(state, connected=True)
    match state.opening:
        case Resume(session):
            state = attrs.evolve(state, session=session)
            return _http(state, "GET", _path(session), None, Call("session"))
        case Prompt():
            session = f"ses_{state.nonce}"
            body: JsonObject = {
                "id": session,
                "location": {"directory": state.cwd},
                "permissions": list(state.rules),
            }
            if state.model is not None:
                body["model"] = state.model
            state = attrs.evolve(state, session=session)
            return _http(state, "POST", "/api/session", body, Call("session"))


def _post(state: OpenCodeState, said: str, tag: str) -> Step:
    number = state.next_message + 1
    inbox = f"msg_{state.nonce}{number:06d}"
    body: JsonObject = {"id": inbox, "text": said, "delivery": "steer"}
    state = attrs.evolve(
        state, next_message=number, posted={**state.posted, inbox: tag}
    )
    path = _path(state.session, "/prompt")
    return _http(state, "POST", path, body, Call("prompt", inbox, tag))


def deliver(state: OpenCodeState, said: str, tag: str) -> Step:
    """Post a message to the session's inbox, once the session is open."""
    if not state.ready:
        return attrs.evolve(state, waiting=(*state.waiting, (said, tag))), [], []
    return _post(state, said, tag)


def interrupt(state: OpenCodeState) -> Step:
    """Ask OpenCode to stop the session's work, or to stop it once it opens.

    OpenCode keeps the messages still in the inbox; they start new work once
    the interrupted work has ended.
    """
    if not state.ready:
        return attrs.evolve(state, interrupt_wanted=True), [], []
    path = _path(state.session, "/interrupt")
    return _http(state, "POST", path, None, Call("other"))


def _opened(state: OpenCodeState) -> Step:
    """Report the session started, then post its first and waiting messages."""
    held = state.waiting
    state = attrs.evolve(state, ready=True, waiting=())
    step: Step = state, [Started(state.pid, state.session)], []
    if isinstance(state.opening, Prompt):
        first = f"{CHILD_NOTE}\n\nTask:\n{state.opening.text}"
        step = _then(step, _post(step[0], first, OPENING_TAG))
    for said, tag in held:
        step = _then(step, _post(step[0], said, tag))
    if step[0].interrupt_wanted:
        step = _then(step, interrupt(attrs.evolve(step[0], interrupt_wanted=False)))
    return step


def _detail(status: int, body: Json) -> str:
    found = obj(body)
    said = text(found.get("message")) or text(obj(found.get("error")).get("message"))
    shown = said or (text(body) or "")
    return f"HTTP {status} {shown}".rstrip() if status else "no connection"


def _ok(status: int) -> bool:
    return OK_LOW <= status < OK_HIGH


def _on_session(state: OpenCodeState, status: int, body: Json) -> Step:
    """Open the session; a resumed one first catches up on its usage.

    While no supervisor ran, the helper and its subagents may have used
    tokens that no checkpoint holds. The resumed session's total, and those
    of its subagents, count what was not yet seen.
    """
    if _ok(status):
        if not isinstance(state.opening, Resume):
            return _opened(state)
        step = _counted(state, state.session, obj(obj(body).get("data")))
        return _then(step, _children(step[0], state.session))
    error = f"opencode could not open the session: {_detail(status, body)}"
    return attrs.evolve(state, failed=True), [TurnEnded("", Usage(), error)], []


def _children(state: OpenCodeState, session: str) -> Step:
    path = f"/api/session?parentID={session}&limit={CHILD_LIMIT}"
    state = attrs.evolve(state, listing=state.listing + 1)
    return _http(state, "GET", path, None, Call("children"))


def _on_children(state: OpenCodeState, call: Call, status: int, body: Json) -> Step:
    """Count each subagent session's total, and look for its own subagents.

    The session is reported started only once every listing has been read.
    A refused listing is asked for once more; if it is refused again, the
    server is ended, so usage that cannot be read is never taken as none.
    """
    if not _ok(status):
        if call.tries < ANSWER_TRIES - 1:
            return _again(state, call)
        return attrs.evolve(state, lost=True), [], []
    step: Step = attrs.evolve(state, listing=state.listing - 1), [], []
    for child in items(obj(body).get("data")):
        info = obj(child)
        session = text(info.get("id")) or ""
        if session:
            step = _then(step, _counted(step[0], session, info))
            step = _then(step, _children(step[0], session))
    if step[0].listing:
        return step
    return _then(step, _opened(step[0]))


def _wake(state: OpenCodeState) -> Step:
    """Start new work for a message left in the inbox after the work ended.

    OpenCode leaves a message in the inbox when its work is interrupted, or
    when the message arrives just as the work ends. OpenCode refuses to mark
    a steer as a steer again, so the message becomes a queued one and then a
    steer: the change back to a steer starts the work that delivers it,
    without stopping any work that is running.
    """
    if state.running or state.waking or not state.carrying:
        return state, [], []
    left = [inbox for inbox in state.posted if inbox in state.accepted]
    if not left:
        return state, [], []
    path = _path(state.session, f"/inbox/{left[0]}")
    queued: JsonObject = {"delivery": "queue"}
    steer: JsonObject = {"delivery": "steer"}
    step = _http(attrs.evolve(state, waking=True), "PATCH", path, queued, Call("other"))
    return _then(step, _http(step[0], "PATCH", path, steer, Call("wake")))


def _on_prompt(state: OpenCodeState, call: Call, status: int, body: Json) -> Step:
    """Note a post OpenCode took, or end the turn for a message it refused.

    A refused message never reaches the helper. The turn's error says so, so
    the caller can send it again, and the message counts as written only after
    the turn ends: a restart before then sends it once more rather than
    losing the error. While other work or messages are still on their way,
    the error waits for that turn to end.
    """
    if _ok(status):
        if call.key in state.posted:
            state = attrs.evolve(state, accepted=state.accepted | {call.key})
        return _wake(state)
    posted = {k: v for k, v in state.posted.items() if k != call.key}
    error = "opencode refused the message, so the helper never saw it: " + _detail(
        status, body
    )
    state = attrs.evolve(
        state,
        posted=posted,
        error=_join(state.error, error, "\n"),
        carried_written=(*state.carried_written, call.tag),
    )
    if state.running or state.posted:
        return state, [], []
    return _close(state)


def _on_reply(state: OpenCodeState, message: JsonObject) -> Step:
    reply = obj(message.get("http"))
    number = integer(reply.get("call"))
    call = state.calls.get(number) if number is not None else None
    if call is None or number is None:
        return state, [], []
    state = attrs.evolve(
        state, calls={k: v for k, v in state.calls.items() if k != number}
    )
    status = integer(reply.get("status")) or 0
    body = reply.get("body")
    if status == UNREACHABLE and call.kind != "session":
        return attrs.evolve(state, lost=True), [], []
    match call.kind:
        case "session":
            return _on_session(state, status, body)
        case "prompt":
            return _on_prompt(state, call, status, body)
        case "reply":
            return _on_answered(state, call, status)
        case "wake":
            return _on_woken(state, status)
        case "resume":
            return _on_resumed(state, status)
        case "children":
            return _on_children(state, call, status, body)
        case _:
            return state, [], []


def _again(state: OpenCodeState, call: Call) -> Step:
    """Send a request once more."""
    sent = call.sent
    method = text(sent.get("method")) or "POST"
    path = text(sent.get("path")) or ""
    return _http(
        state, method, path, sent.get("body"), attrs.evolve(call, tries=call.tries + 1)
    )


def _on_answered(state: OpenCodeState, call: Call, status: int) -> Step:
    """Report an answer written once OpenCode took it.

    A refused answer is sent once more. If OpenCode refuses it again, the
    server is ended: the helper would otherwise wait for the answer with no
    end, and the answer stays in the run record as not yet given.
    """
    if _ok(status):
        return state, [Written(call.tag)], []
    if call.tries < ANSWER_TRIES - 1:
        return _again(state, call)
    return attrs.evolve(state, lost=True), [], []


def _on_woken(state: OpenCodeState, status: int) -> Step:
    """Start the work some other way when OpenCode would not change the message.

    Resuming an idle session also starts work on the messages in its inbox.
    """
    state = attrs.evolve(state, waking=False)
    if _ok(status) or state.running or not state.carrying:
        return state, [], []
    path = _path(state.session, "/interrupt?resume=true")
    return _http(attrs.evolve(state, waking=True), "POST", path, None, Call("resume"))


def _on_resumed(state: OpenCodeState, status: int) -> Step:
    """End the server when OpenCode keeps messages but will not start work on them.

    The messages stay undelivered in the run record, so the caller is never
    told the helper saw them, and nothing is left to start work later.
    """
    state = attrs.evolve(state, waking=False)
    if _ok(status) or state.running or not state.carrying:
        return state, [], []
    return attrs.evolve(state, lost=True), [], []


def _tokens(data: JsonObject) -> Usage:
    tokens = obj(data.get("tokens"))
    cache = obj(tokens.get("cache"))
    return Usage(
        input=integer(tokens.get("input")) or 0,
        output=integer(tokens.get("output")) or 0,
        cache_read=integer(cache.get("read")) or 0,
        cache_write=integer(cache.get("write")) or 0,
        thinking=integer(tokens.get("reasoning")) or 0,
    )


def _error_text(data: JsonObject) -> str:
    error = obj(data.get("error"))
    kind = text(error.get("type")) or ""
    said = text(error.get("message")) or ""
    return _join(kind, said, ": ") or "failed"


def _on_step(state: OpenCodeState, data: JsonObject) -> Step:
    """Make a failed step of the session's own work the turn's error.

    A step the caller's interrupt cut off is not an error.
    """
    failure = obj(data.get("error"))
    own = text(data.get("sessionID")) == state.session
    if failure and own and text(failure.get("type")) != ABORTED:
        state = attrs.evolve(state, error=_join(state.error, _error_text(data), "\n"))
    return state, [Progress()], []


def _less(total: Usage, before: Usage) -> Usage:
    return Usage(
        input=max(0, total.input - before.input),
        output=max(0, total.output - before.output),
        cache_read=max(0, total.cache_read - before.cache_read),
        cache_write=max(0, total.cache_write - before.cache_write),
        thinking=max(0, total.thinking - before.thinking),
    )


def _on_usage(state: OpenCodeState, data: JsonObject) -> Step:
    """Count what a session used since its last total, and keep it for a restart.

    OpenCode reports each session's running total, which also counts model
    calls outside the steps, such as the one that names the session. Every
    session on the run's server counts, so the helper's subagents do too.
    """
    return _counted(state, text(data.get("sessionID")) or "", data)


def _most(first: Usage, second: Usage) -> Usage:
    return Usage(
        input=max(first.input, second.input),
        output=max(first.output, second.output),
        cache_read=max(first.cache_read, second.cache_read),
        cache_write=max(first.cache_write, second.cache_write),
        thinking=max(first.thinking, second.thinking),
    )


def _counted(state: OpenCodeState, session: str, data: JsonObject) -> Step:
    """Add a session's running total beyond the one already seen.

    The totals seen are saved with the unreported usage in one checkpoint, so
    a restart counts neither twice. A total older than one already seen
    counts nothing and does not lower it.
    """
    before = state.seen.get(session, Usage())
    total = _most(_tokens(data), before)
    used = state.used.plus(_less(total, before))
    seen = {**state.seen, session: total}
    state = attrs.evolve(state, used=used, seen=seen)
    saved = tally.saving(UNREPORTED_KEY, ACCOUNTED_KEY, used, state.accounted)
    totals: JsonObject = {k: v.to_json() for k, v in seen.items()}
    return state, [Checkpoint({**saved.data, SEEN_KEY: totals}), Progress()], []


def _on_text(state: OpenCodeState, data: JsonObject) -> OpenCodeState:
    """Keep the text of the newest reply; its parts join in order."""
    reply_id = text(data.get("assistantMessageID")) or ""
    said = text(data.get("text")) or ""
    if reply_id != state.reply_id:
        return attrs.evolve(state, reply_id=reply_id, said=(said,) if said else ())
    return attrs.evolve(state, said=(*state.said, said) if said else state.said)


def _on_end(state: OpenCodeState, kind: str, data: JsonObject) -> Step:
    """End the turn for the caller, or carry it on into the next work.

    While a posted message is not yet delivered, OpenCode will start work on
    it, so the caller's turn goes on: ending it now would show the helper idle
    while it still works. The carried turn's reply and errors join the ones
    that follow.
    """
    error = state.error
    if kind == "session.execution.failed":
        error = _join(error, _error_text(data), "\n")
    said = "\n".join(state.said)
    state = attrs.evolve(state, running=False, said=(), reply_id="", error="")
    if state.posted:
        state = attrs.evolve(
            state,
            carrying=True,
            carried=_join(state.carried, said, "\n\n"),
            carried_error=_join(state.carried_error, error, "\n"),
        )
        return _wake(state)
    return _close(attrs.evolve(state, error=error), said)


def _close(state: OpenCodeState, said: str = "") -> Step:
    """End the caller's turn with every carried reply, error and usage.

    The turn's end comes before the written reports of refused messages, so a
    restart in between sends them again rather than losing their error. A
    message delivered after a refused one waits with it: the run record keeps
    one delivered position, so reporting the later one first would pass over
    the refusal.
    """
    said = _join(state.carried, said, "\n\n")
    error = _join(state.carried_error, state.error, "\n")
    accounted = state.accounted.plus(state.used)
    cleared = tally.saving(UNREPORTED_KEY, ACCOUNTED_KEY, Usage(), accounted)
    written = [Written(tag) for tag in state.carried_written]
    after = attrs.evolve(
        state,
        used=Usage(),
        accounted=accounted,
        error="",
        carrying=False,
        carried="",
        carried_error="",
        carried_written=(),
    )
    return after, [TurnEnded(said, state.used, error), cleared, *written], []


REUSABLE_ACTIONS = frozenset({"shell", "read", "glob", "grep", "list"})
"""Permissions whose resources say all the action does: a command, or a read.

An edit names only its files, not the change, so it is never reused.
"""


def _on_permission(state: OpenCodeState, data: JsonObject) -> Step:
    handle = text(data.get("id")) or ""
    action = text(data.get("action")) or ""
    resources = " ".join(text(r) or "" for r in items(data.get("resources")))
    shown = _join(action, resources, ": ")
    entry: JsonObject = {"kind": "permission", "session": data.get("sessionID")}
    request = VendorRequest(
        "approval",
        shown,
        list(APPROVAL_OPTIONS),
        data,
        state.cwd,
        reusable=action in REUSABLE_ACTIONS,
    )
    state = attrs.evolve(state, requests={**state.requests, handle: entry})
    return state, [Asked(handle, request)], []


def _on_form(state: OpenCodeState, form: JsonObject) -> Step:
    """Ask the caller a question the helper put in a form."""
    handle = text(form.get("id")) or ""
    fields = [obj(f) for f in items(form.get("fields"))]
    wording = "\n".join(
        text(f.get("description")) or text(f.get("title")) or "" for f in fields
    )
    first = fields[0] if fields else {}
    options = [text(obj(o).get("value")) or "" for o in items(first.get("options"))]
    keys: list[Json] = [text(f.get("key")) or "" for f in fields]
    entry: JsonObject = {"kind": "form", "session": form.get("sessionID"), "keys": keys}
    request = VendorRequest("question", wording, options, form, state.cwd)
    state = attrs.evolve(state, requests={**state.requests, handle: entry})
    return state, [Asked(handle, request)], []


def _on_session_event(state: OpenCodeState, kind: str, data: JsonObject) -> Step:
    match kind:
        case "session.inbox.delivered":
            inbox = text(data.get("inboxID")) or ""
            tag = state.posted.get(inbox)
            if tag is None:
                return state, [Progress()], []
            posted = {k: v for k, v in state.posted.items() if k != inbox}
            state = attrs.evolve(
                state, posted=posted, accepted=state.accepted - {inbox}
            )
            if state.carried_written:
                held = (*state.carried_written, tag)
                return attrs.evolve(state, carried_written=held), [Progress()], []
            return state, [Written(tag), Progress()], []
        case "session.execution.started":
            state = attrs.evolve(state, running=True, carrying=False, waking=False)
            return state, [Progress()], []
        case "session.text.ended":
            return _on_text(state, data), [Progress()], []
        case _ if kind in ENDINGS:
            return _on_end(state, kind, data)
        case _:
            return state, [Progress()], []


def reduce(state: OpenCodeState, message: JsonObject) -> Step:
    """Translate one event or HTTP reply from OpenCode into signals and requests."""
    if "http" in message:
        return _on_reply(state, message)
    kind = text(message.get("type")) or ""
    data = obj(message.get("data"))
    if kind == "server.connected":
        return (state, [], []) if state.connected else begin(state)
    if kind in STEPS:
        return _on_step(state, data)
    if kind == USAGE_UPDATED:
        return _on_usage(state, data)
    if kind == "permission.asked":
        return _on_permission(state, data)
    if kind == "form.created":
        return _on_form(state, obj(data.get("form")))
    if state.session and text(data.get("sessionID")) == state.session:
        return _on_session_event(state, kind, data)
    return state, [], []


def _answer_text(decision: Decision | Timeout) -> str:
    match decision:
        case Answer(said) | Deny(said):
            return said
        case Allow():
            return "allow"
        case Timeout():
            return NO_ANSWER


def _permission_body(decision: Decision | Timeout) -> JsonObject:
    match decision:
        case Allow():
            return {"decision": "once"}
        case Deny(reason):
            return {"decision": "reject", "message": refusal(reason)}
        case Answer(said):
            return {"decision": "reject", "message": said}
        case Timeout():
            return {"decision": "reject", "message": NO_ANSWER}


def reply(
    state: OpenCodeState, handle: str, decision: Decision | Timeout, tag: str
) -> Step:
    """Answer one of OpenCode's requests; Written(tag) follows once it is sent.

    A permission gets OpenCode's own refusal with the caller's reason, and a
    form gets the caller's answer in each of its fields. An answer to a
    request this server never raised, such as one from before a restart, is
    reported written at once, since nothing waits for it.
    """
    entry = state.requests.get(handle)
    if entry is None:
        return state, [Written(tag)], []
    remaining = {h: r for h, r in state.requests.items() if h != handle}
    state = attrs.evolve(state, requests=remaining)
    session = text(entry.get("session")) or state.session
    if entry.get("kind") == "form":
        said = _answer_text(decision)
        answer: JsonObject = {text(k) or "": said for k in items(entry.get("keys"))}
        path = _path(session, f"/form/{handle}/reply")
        return _http(
            state, "POST", path, {"answer": answer}, Call("reply", handle, tag)
        )
    path = _path(session, f"/permission/{handle}/reply")
    body = _permission_body(decision)
    return _http(state, "POST", path, body, Call("reply", handle, tag))


@attrs.frozen
class OpenCodeLaunch:
    """How to start OpenCode for one run."""

    executable: str
    folder: Path
    cwd: Path
    env: dict[str, str]
    model: str | None = None
    effort: str | None = None
    ask_approvals: bool = False
    checkpoints: JsonObject = attrs.field(factory=dict)
    accounted: Usage = attrs.field(factory=Usage)
    start_timeout: float | None = None


def version_warning(executable: str) -> tuple[str | None, str | None]:
    """Return OpenCode's version and a warning when it is outside the tested set.

    Raises:
        VendorStartError: The version is not 2.x or 3.x. OpenCode 1 has no
            session inbox, and a later major version is not known to keep it.
    """
    try:
        done = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None, f"cannot read the version of {executable}"
    words = done.stdout.strip().split()
    found = words[-1].removeprefix("v") if words else None
    major = (found or "").partition(".")[0]
    if major.isdigit() and not OLDEST_MAJOR <= int(major) <= NEWEST_MAJOR:
        msg = (
            f"OpenCode {found} is not supported: counterpart-delegate needs OpenCode "
            f"{OLDEST_MAJOR}.x or {NEWEST_MAJOR}.x, whose server has the session "
            "inbox it uses"
        )
        raise VendorStartError(msg)
    if found is None or not found.startswith(TESTED_VERSION + "."):
        return found, f"OpenCode {found} is outside the tested version {TESTED_VERSION}"
    return found, None


def initial_state(launch: OpenCodeLaunch) -> OpenCodeState:
    """Restore usage checkpoints and prepare the first OpenCode request."""
    used = tally.carried(
        launch.checkpoints, UNREPORTED_KEY, ACCOUNTED_KEY, launch.accounted
    )
    return OpenCodeState(
        pid=0,
        cwd=str(launch.cwd),
        opening=Prompt(""),
        nonce=uuid.uuid4().hex,
        model=model_ref(launch.model, launch.effort),
        rules=rules(ask_approvals=launch.ask_approvals),
        used=used,
        accounted=launch.accounted,
        seen={
            k: Usage.from_json(v)
            for k, v in obj(launch.checkpoints.get(SEEN_KEY)).items()
        },
    )


class OpenCodeSession:
    """An OpenCode session that implements the vendor port."""

    def __init__(
        self, launch: OpenCodeLaunch, start: TransportFactory | None = None
    ) -> None:
        """Prepare a session; nothing runs until `open`.

        Raises:
            VendorStartError: The model or effort cannot be given to OpenCode.
        """
        self._launch = launch
        limit = launch.start_timeout or START_LIMIT
        self._start = start or partial(ServeTransport, start_limit=limit)
        self._transport: Transport | None = None
        self._pump: Pump | None = None
        self._state = initial_state(launch)

    def _pipe(self) -> Transport:
        if self._transport is None:
            msg = "the session is not open"
            raise VendorStartError(msg)
        return self._transport

    def _apply(self, step: Step) -> list[Signal]:
        self._state, signals, outgoing = step
        pipe = self._pipe()
        for message, tag in outgoing:
            pipe.send(message, tag)
        if self._state.failed or self._state.lost:
            pipe.close()
        return signals

    def _queue(self, signals: list[Signal]) -> None:
        if self._pump is not None:
            for signal in signals:
                self._pump.add(signal)

    def open(self, opening: Opening) -> None:
        """Start the server; the session opens once its event stream connects.

        A server that does not start in time is ended and started once more.

        Raises:
            VendorStartError: The server did not start on the second try.
        """
        launch = self._launch
        argv = serve_argv(launch.executable)
        try:
            self._transport = self._start(argv, launch.env, launch.cwd, launch.folder)
        except VendorStartError:
            self._transport = self._start(argv, launch.env, launch.cwd, launch.folder)
        self._pump = Pump(self._transport, self._take)
        self._state = attrs.evolve(
            self._state, pid=self._transport.pid, opening=opening
        )

    def deliver(self, said: str, tag: str) -> bool:
        """Post the helper a message; Written(tag) follows once OpenCode delivers it."""
        if self._pipe().writes_settled() and self._pipe().exit_code() is not None:
            return False
        self._queue(self._apply(deliver(self._state, said, tag)))
        return True

    def reply(self, handle: str, decision: Decision | Timeout, tag: str) -> bool:
        """Send the answer to OpenCode's request; Written(tag) follows once sent."""
        self._queue(self._apply(reply(self._state, handle, decision, tag)))
        return True

    def interrupt(self) -> None:
        """Ask OpenCode to stop the session's work."""
        self._queue(self._apply(interrupt(self._state)))

    def close(self) -> None:
        """End the server and its process tree."""
        if self._transport is not None:
            self._transport.close()

    def next_signal(self, timeout: float) -> Signal | None:
        """Return the next signal from OpenCode, waiting at most `timeout`.

        The pump reads the event stream to its end before reporting the exit.
        """
        if self._pump is None:
            msg = "the session is not open"
            raise VendorStartError(msg)
        return self._pump.next_signal(timeout)

    def _take(self, received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [] if received.tag == HTTP_TAG else [received]
        return self._apply(reduce(self._state, received))
