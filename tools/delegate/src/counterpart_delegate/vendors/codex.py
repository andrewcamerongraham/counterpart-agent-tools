# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Codex as a vendor session: `codex app-server` over JSON-RPC on stdio.

A run is one Codex thread. A message starts a turn with `turn/start` when the
helper is idle and joins the running turn with `turn/steer` when it is busy.
Codex's approval and question requests are JSON-RPC requests, answered with
JSON-RPC responses.

`reduce` and the functions beside it are pure: each takes the reducer's state
and returns the new state, the signals, and the messages to send. The session
owns the process and the pipes.
"""

import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from counterpart_delegate.jsonv import Json, JsonObject, integer, items, obj, text
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors.pipe import (
    ProcessTransport,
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
from counterpart_delegate.vendors.wording import APPROVAL_OPTIONS, CHILD_NOTE, NO_ANSWER

TESTED_VERSION = "0.164"
RPC_TAG = "codex-rpc"
OPENING_TAG = "opening"
SANDBOX = "danger-full-access"
USAGE_KEY = "codex_usage"
UNREPORTED_KEY = "codex_unreported"
ACCOUNTED_KEY = "codex_accounted"
HELD_PREFIX = "refusal:"
REASONS_KEY = "codex_reasons"
CARRIED_KEY = "codex_carried"
REPLAY_PREFIX = "reason:"
METHOD_NOT_FOUND = -32601
CLIENT: JsonObject = {"name": "counterpart-delegate", "version": "1"}
SHELLS = frozenset(
    f"{folder}{shell}"
    for folder in ("", "/bin/", "/usr/bin/")
    for shell in ("bash", "sh", "zsh")
)
NOT_LITERAL = frozenset("$`\\;&|<>(){}\n\r")
OWN_COMMANDS = frozenset({"ask", "note"})
WRAP_FLAGS = frozenset({"-c", "-lc"})
WRAPPED = 3
OWN_WORDS = 2
COMMAND_APPROVAL = "item/commandExecution/requestApproval"
FILE_APPROVAL = "item/fileChange/requestApproval"
PERMISSIONS_APPROVAL = "item/permissions/requestApproval"
USER_INPUT = "item/tool/requestUserInput"
ELICITATION = "mcpServer/elicitation/request"
ASYNC_QUESTION = "asyncQuestion"

type Outgoing = list[tuple[JsonObject, str]]


@dataclass(frozen=True, slots=True)
class Call:
    """A request we sent and are waiting on.

    A message's `tag` and text travel with its `turn/start` or `turn/steer`,
    so the reply can report it written, or start a turn with it instead.
    """

    method: str
    tag: str = ""
    said: str = ""
    turn: str = ""
    answer: bool = False


@dataclass(frozen=True, slots=True)
class CodexState:
    """What the reducer remembers about the thread, its turn and open requests."""

    pid: int
    cwd: str
    opening: Opening
    thread_settings: JsonObject
    effort: str | None = None
    ask_approvals: bool = False
    thread: str = ""
    turn: str = ""
    starting: bool = False
    steering: bool = False
    interrupt_wanted: bool = False
    failed: bool = False
    next_id: int = 0
    calls: dict[int, Call] = field(default_factory=dict)
    waiting: tuple[tuple[str, str], ...] = ()
    requests: dict[str, JsonObject] = field(default_factory=dict)
    said: str = ""
    error: str = ""
    mark: Usage = field(default_factory=Usage)
    used: Usage = field(default_factory=Usage)
    accounted: Usage = field(default_factory=Usage)
    held: dict[str, tuple[JsonObject, str]] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    carried: str = ""
    carried_error: str = ""
    ending: tuple[str, str] | None = None


type Step = tuple[CodexState, list[Signal], Outgoing]


def _request(state: CodexState, method: str, params: JsonObject, call: Call) -> Step:
    request_id = state.next_id + 1
    message: JsonObject = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": params,
    }
    calls = {**state.calls, request_id: call}
    return replace(state, next_id=request_id, calls=calls), [], [(message, RPC_TAG)]


def _then(first: Step, more: Step) -> Step:
    """Join two steps: `more` was computed from the state `first` returned."""
    return more[0], first[1] + more[1], first[2] + more[2]


def begin(state: CodexState) -> Step:
    """Open the connection; the thread opens once Codex has initialized."""
    return _request(state, "initialize", {"clientInfo": CLIENT}, Call("initialize"))


def _open_thread(state: CodexState) -> Step:
    notice: JsonObject = {"jsonrpc": "2.0", "method": "initialized"}
    match state.opening:
        case Resume(session):
            params: JsonObject = {**state.thread_settings, "threadId": session}
            step = _request(state, "thread/resume", params, Call("thread/resume"))
        case Prompt():
            params = dict(state.thread_settings)
            step = _request(state, "thread/start", params, Call("thread/start"))
    return step[0], step[1], [(notice, RPC_TAG), *step[2]]


def _input(said: str) -> list[Json]:
    return [{"type": "text", "text": said}]


def _start_turn(state: CodexState, said: str, tag: str) -> Step:
    params: JsonObject = {"threadId": state.thread, "input": _input(said)}
    if state.effort:
        params["effort"] = state.effort
    state = replace(state, starting=True)
    return _request(state, "turn/start", params, Call("turn/start", tag, said))


def deliver(state: CodexState, said: str, tag: str) -> Step:
    """Hand the helper a message: steer the running turn, or start one.

    Messages go one at a time and in order: until the thread is open, while
    another message is on its way, while earlier messages wait, or while an
    ended turn waits for Codex's replies to its steers, it waits.
    """
    if (
        not state.thread
        or state.starting
        or state.steering
        or state.waiting
        or state.ending is not None
    ):
        return replace(state, waiting=(*state.waiting, (said, tag))), [], []
    if state.turn:
        return _steer(replace(state, steering=True), said, tag)
    return _start_turn(state, said, tag)


def _steer(state: CodexState, said: str, tag: str, *, answer: bool = False) -> Step:
    params: JsonObject = {
        "threadId": state.thread,
        "expectedTurnId": state.turn,
        "input": _input(said),
    }
    call = Call("turn/steer", tag, said, state.turn, answer)
    return _request(state, "turn/steer", params, call)


def _answer(state: CodexState, said: str, tag: str) -> Step:
    """Hand the running turn an answer it waits for, ahead of queued messages.

    Only the caller's messages need their order: the run counts them up to
    the highest one written, while an answer is tracked on its own. So an
    answer steers a running turn at once, since the turn may be waiting on
    it, and otherwise queues like a message.
    """
    if state.thread and state.turn and not state.starting:
        return _steer(state, said, tag, answer=True)
    return deliver(state, said, tag)


def _flush(state: CodexState) -> Step:
    """Deliver the messages that waited; each one waits again if it must."""
    held = state.waiting
    step: Step = replace(state, waiting=()), [], []
    for said, tag in held:
        step = _then(step, deliver(step[0], said, tag))
    return step


def interrupt(state: CodexState) -> Step:
    """Ask Codex to end the running turn, or the turn that is starting."""
    if state.turn:
        params: JsonObject = {"threadId": state.thread, "turnId": state.turn}
        return _request(state, "turn/interrupt", params, Call("turn/interrupt"))
    if state.starting:
        return replace(state, interrupt_wanted=True), [], []
    return state, [], []


def _error_text(message: JsonObject) -> str:
    error = obj(message.get("error"))
    return text(error.get("message")) or str(error) or "unknown error"


def _on_thread(state: CodexState, message: JsonObject) -> Step:
    if "error" in message:
        error = f"codex could not open the thread: {_error_text(message)}"
        return replace(state, failed=True), [TurnEnded("", Usage(), error)], []
    thread = text(obj(obj(message.get("result")).get("thread")).get("id")) or ""
    state = replace(state, thread=thread)
    step: Step = state, [Started(state.pid, thread)], []
    if isinstance(state.opening, Prompt):
        step = _then(step, _start_turn(state, state.opening.text, OPENING_TAG))
    return _then(step, _flush(step[0]))


def _after_start(state: CodexState) -> Step:
    state = replace(state, starting=False)
    step: Step = state, [], []
    if state.interrupt_wanted and state.turn:
        step = interrupt(replace(state, interrupt_wanted=False))
    return _then(step, _flush(step[0]))


def _on_turn_start(state: CodexState, call: Call, message: JsonObject) -> Step:
    """Report a message written once its turn starts.

    Codex refuses a start while a turn runs, so the message then steers that
    turn. Any other refusal is final: the turn ends with an error saying the
    helper never saw the message, so the caller can send it again, and only
    then does the message count as handled. A restart between the two sends
    the message once more rather than losing the error.
    """
    if "error" not in message:
        turn = text(obj(obj(message.get("result")).get("turn")).get("id")) or ""
        state = replace(state, turn=state.turn or turn)
        return _then((state, [Written(call.tag)], []), _after_start(state))
    if state.turn:
        return _after_start(_first(state, call.said, call.tag))
    error = (
        f"codex refused the message, so the helper never saw it: {_error_text(message)}"
    )
    state = replace(state, starting=False, interrupt_wanted=False)
    state, signals, outgoing = _close_turn(state, "", error)
    return state, [*signals, Written(call.tag)], outgoing


def _first(state: CodexState, said: str, tag: str) -> CodexState:
    """Put a message back at the front of the queue, ahead of later ones."""
    return replace(state, waiting=((said, tag), *state.waiting))


def _steers_out(state: CodexState, turn: str) -> bool:
    return any(
        c.method == "turn/steer" and c.turn == turn for c in state.calls.values()
    )


def _on_steer(state: CodexState, call: Call, message: JsonObject) -> Step:
    """Report a steer written, or queue its message again at the front.

    A message refused while its turn still runs waits for that turn to end.
    A refusal held for this steer's reason goes at once, since the turn waits
    for it; the reason then keeps the caller's tag, so the caller's answer
    counts as written only once Codex takes the reason. A turn that ended
    while this steer was out ends for the caller once its last steer is
    answered, so a refused message carries the turn on.
    """
    if not call.answer:
        state = replace(state, steering=False)
    signals: list[Signal] = []
    outgoing: Outgoing = []
    if "error" not in message:
        signals.append(Written(call.tag))
    else:
        if call.tag in state.held:
            held = dict(state.held)
            response, caller_tag = held.pop(call.tag)
            state = _retag(replace(state, held=held), call.tag, caller_tag)
            outgoing.append((response, RPC_TAG))
            call = replace(call, tag=caller_tag)
        state = _first(state, call.said, call.tag)
        if state.turn and state.turn == call.turn:
            return state, signals, outgoing
    if state.ending is None:
        return _then((state, signals, outgoing), _flush(state))
    if _steers_out(state, call.turn):
        return state, signals, outgoing
    said, error = state.ending
    state = replace(state, ending=None)
    return _then((state, signals, outgoing), _close_turn(state, said, error))


def _on_response(state: CodexState, message: JsonObject) -> Step:
    request_id = integer(message.get("id"))
    call = state.calls.get(request_id) if request_id is not None else None
    if call is None or request_id is None:
        return state, [], []
    state = replace(
        state, calls={k: v for k, v in state.calls.items() if k != request_id}
    )
    match call.method:
        case "initialize":
            return _open_thread(state)
        case "thread/start" | "thread/resume":
            return _on_thread(state, message)
        case "turn/start":
            return _on_turn_start(state, call, message)
        case "turn/steer":
            return _on_steer(state, call, message)
        case _:
            return state, [], []


def _usage(total: JsonObject) -> Usage:
    cached = integer(total.get("cachedInputTokens")) or 0
    return Usage(
        input=(integer(total.get("inputTokens")) or 0) - cached,
        output=integer(total.get("outputTokens")) or 0,
        cache_read=cached,
        cache_write=integer(total.get("cacheWriteInputTokens")) or 0,
        thinking=integer(total.get("reasoningOutputTokens")) or 0,
    )


def _minus(after: Usage, before: Usage) -> Usage:
    return Usage(
        after.input - before.input,
        after.output - before.output,
        after.cache_read - before.cache_read,
        after.cache_write - before.cache_write,
        after.thinking - before.thinking,
    )


def _recorded(checkpoints: JsonObject, key: str) -> Usage:
    recorded = checkpoints.get(key)
    return Usage() if recorded is None else Usage.from_json(recorded)


def saved_reasons(checkpoints: JsonObject) -> dict[str, str]:
    """Return the refusal reasons Codex had not taken before a restart."""
    found = (text(entry) for entry in items(checkpoints.get(REASONS_KEY)))
    return {f"{REPLAY_PREFIX}{n}": said for n, said in enumerate(found) if said}


def restore(state: CodexState, checkpoints: JsonObject) -> CodexState:
    """Queue the refusal reasons a restarted session must still send.

    A turn carried on into a queued message's turn keeps its reply and error,
    so the caller still gets them when the next turn ends.
    """
    reasons = saved_reasons(checkpoints)
    waiting = tuple((said, tag) for tag, said in reasons.items())
    carried = obj(checkpoints.get(CARRIED_KEY))
    return replace(
        state,
        reasons=reasons,
        waiting=waiting,
        carried=text(carried.get("text")) or "",
        carried_error=text(carried.get("error")) or "",
    )


def _saving(state: CodexState) -> Checkpoint:
    return Checkpoint({REASONS_KEY: list(state.reasons.values())})


def _retag(state: CodexState, old: str, new: str) -> CodexState:
    if old not in state.reasons:
        return state
    reasons = {(new if t == old else t): said for t, said in state.reasons.items()}
    return replace(state, reasons=reasons)


def baseline(checkpoints: JsonObject, accounted: Usage) -> tuple[Usage, Usage]:
    """Return a resumed thread's running total and the usage not yet reported.

    `accounted` is the run's recorded usage total. The saved unreported usage
    counts only while that total is still the one it was saved against: a
    different total means the turn end that reported it was recorded before a
    restart. A new thread, or one with no recorded usage, starts from zero.
    """
    mark = _recorded(checkpoints, USAGE_KEY)
    if _recorded(checkpoints, ACCOUNTED_KEY) != accounted:
        return mark, Usage()
    return mark, _recorded(checkpoints, UNREPORTED_KEY)


def _on_usage(state: CodexState, params: JsonObject) -> Step:
    total = _usage(obj(obj(params.get("tokenUsage")).get("total")))
    used = state.used.plus(_minus(total, state.mark))
    state = replace(state, mark=total, used=used)
    saved: JsonObject = {
        USAGE_KEY: total.to_json(),
        UNREPORTED_KEY: used.to_json(),
        ACCOUNTED_KEY: state.accounted.to_json(),
    }
    return state, [Checkpoint(saved)], []


def _on_turn_completed(state: CodexState, params: JsonObject) -> Step:
    turn = obj(params.get("turn"))
    error = ""
    if text(turn.get("status")) == "failed":
        reported = text(obj(turn.get("error")).get("message"))
        error = reported or state.error or "failed"
    if _steers_out(state, state.turn):
        ending = (state.said, error)
        return replace(state, turn="", said="", error="", ending=ending), [], []
    return _close_turn(state, state.said, error)


def _close_turn(state: CodexState, said: str, error: str) -> Step:
    """End the turn for the caller, or carry it on into a queued input's turn.

    A message that waited for the turn to end starts a new turn at once. The
    caller sees that as one turn, as a message given to a busy helper is: the
    turn ends only when no queued input starts another, and its result joins
    every carried turn's reply, error and usage. Ending it earlier would show
    the helper idle while Codex still works. Every refusal on the way stays in
    the error. The carried reply and errors are saved before anything else is
    reported, so a restart keeps them, and the record is cleared just before
    the turn ends, so a restart never reports them twice. A crash between the
    two loses only what the resume note already quotes: the messages of the
    turn in flight.
    """
    said = "\n\n".join(part for part in (state.carried, said) if part)
    error = "\n".join(part for part in (state.carried_error, error) if part)
    state = replace(state, turn="", said="", error="")
    after, signals, outgoing = _flush(state)
    if after.starting:
        after = replace(after, carried=said, carried_error=error)
        if not said and not error:
            return after, signals, outgoing
        saved = Checkpoint({CARRIED_KEY: {"text": said, "error": error}})
        return after, [saved, *signals], outgoing
    accounted = state.accounted.plus(state.used)
    cleared = Checkpoint(
        {UNREPORTED_KEY: Usage().to_json(), ACCOUNTED_KEY: accounted.to_json()}
    )
    ended = TurnEnded(said, state.used, error)
    after = replace(
        after, used=Usage(), accounted=accounted, carried="", carried_error=""
    )
    reported: list[Signal] = [ended, cleared, *signals]
    if state.carried or state.carried_error:
        reported.insert(0, Checkpoint({CARRIED_KEY: {}}))
    return after, reported, outgoing


def _on_async_question(state: CodexState, item: JsonObject) -> Step:
    """Ask the caller a question Codex put to the user.

    Codex asks with a message marked for later delivery and then waits; the
    answer goes back to it as input to the running turn.
    """
    asked = [obj(q) for q in items(item.get("questions"))]
    wording = "\n".join(text(q.get("title")) or "" for q in asked)
    labels = [text(o) or "" for o in items(asked[0].get("options"))]
    handle = f"{state.pid}:{text(item.get('id')) or ''}"
    entry: JsonObject = {"method": ASYNC_QUESTION, "params": {"questions": list(asked)}}
    content: JsonObject = {"method": ASYNC_QUESTION, "item": item}
    request = VendorRequest("question", wording, labels, content, state.cwd)
    state = replace(state, requests={**state.requests, handle: entry})
    return state, [Asked(handle, request)], []


def _on_notification(state: CodexState, method: str, params: JsonObject) -> Step:
    match method:
        case "turn/started":
            turn = text(obj(params.get("turn")).get("id")) or ""
            return replace(state, turn=state.turn or turn), [Progress()], []
        case "turn/completed":
            return _on_turn_completed(state, params)
        case "item/completed":
            item = obj(params.get("item"))
            if item.get("type") != "agentMessage":
                return state, [Progress()], []
            if item.get("delivery") == "async" and items(item.get("questions")):
                return _on_async_question(state, item)
            return replace(state, said=text(item.get("text")) or ""), [Progress()], []
        case "thread/tokenUsage/updated":
            return _on_usage(state, params)
        case "error" if params.get("willRetry") is not True:
            reported = text(obj(params.get("error")).get("message")) or ""
            return replace(state, error=reported or state.error), [Progress()], []
        case _:
            return state, [Progress()], []


def own_command(command: str) -> bool:
    """Return whether a shell command is one plain `dg ask` or `dg note` call.

    Only literal words count: the command may hold no character that lets the
    shell expand, substitute, redirect or join commands, so a word that needs
    any of them asks the caller. A wrapper such as `/bin/bash -lc '...'` is
    looked through when its shell is one of the known shell paths.
    """
    if any(mark in NOT_LITERAL for mark in command):
        return False
    try:
        words = shlex.split(command)
        if len(words) == WRAPPED and words[0] in SHELLS and words[1] in WRAP_FLAGS:
            words = shlex.split(words[2])
    except ValueError:
        return False
    return len(words) >= OWN_WORDS and words[0] == "dg" and words[1] in OWN_COMMANDS


def _respond(request_id: Json, result: JsonObject) -> JsonObject:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _shown_command(params: JsonObject) -> str:
    return text(params.get("command")) or ""


def _vendor_request(
    state: CodexState, method: str, params: JsonObject
) -> VendorRequest:
    content: JsonObject = {"method": method, "params": params}
    cwd = text(params.get("cwd")) or state.cwd
    options = list(APPROVAL_OPTIONS)
    match method:
        case "item/commandExecution/requestApproval":
            shown = f"shell: {_shown_command(params)}"
        case "item/fileChange/requestApproval":
            shown = f"file change: {text(params.get('reason')) or ''}".rstrip()
        case "item/permissions/requestApproval":
            reason = text(params.get("reason")) or ""
            shown = f"extra permissions: {reason}".rstrip()
        case _:
            asked = [obj(q) for q in items(params.get("questions"))]
            wording = "\n".join(text(q.get("question")) or "" for q in asked)
            first = asked[0] if asked else {}
            labels = [
                text(obj(o).get("label")) or "" for o in items(first.get("options"))
            ]
            return VendorRequest("question", wording, labels, content, cwd)
    return VendorRequest("approval", shown, options, content, cwd)


def _on_server_request(
    state: CodexState, request_id: Json, method: str, params: JsonObject
) -> Step:
    if method == ELICITATION:
        return state, [], [(_respond(request_id, {"action": "decline"}), RPC_TAG)]
    if method == COMMAND_APPROVAL and own_command(_shown_command(params)):
        return state, [], [(_respond(request_id, {"decision": "accept"}), RPC_TAG)]
    if method not in {
        COMMAND_APPROVAL,
        FILE_APPROVAL,
        PERMISSIONS_APPROVAL,
        USER_INPUT,
    }:
        error: JsonObject = {
            "code": METHOD_NOT_FOUND,
            "message": f"counterpart-delegate does not handle {method}",
        }
        refusal: JsonObject = {"jsonrpc": "2.0", "id": request_id, "error": error}
        return state, [], [(refusal, RPC_TAG)]
    handle = f"{state.pid}:{request_id}"
    entry: JsonObject = {"id": request_id, "method": method, "params": params}
    state = replace(state, requests={**state.requests, handle: entry})
    return state, [Asked(handle, _vendor_request(state, method, params))], []


def _release(step: Step) -> Step:
    """Act on each message Codex has now taken.

    A held refusal whose reason Codex took is sent. A refusal reason Codex
    took is no longer saved for a restart; it is dropped after its Written,
    so a crash between the two sends the reason again rather than losing it.
    """
    state, signals, outgoing = step
    if not state.held and not state.reasons:
        return step
    held = dict(state.held)
    reasons = dict(state.reasons)
    kept: list[Signal] = []
    sent = list(outgoing)
    for signal in signals:
        taken = isinstance(signal, Written) and signal.tag in reasons
        if isinstance(signal, Written) and signal.tag in held:
            sent.append(held.pop(signal.tag))
        else:
            kept.append(signal)
        if taken and isinstance(signal, Written):
            reasons.pop(signal.tag)
            kept.append(_saving(replace(state, reasons=reasons)))
    return replace(state, held=held, reasons=reasons), kept, sent


def _translate(state: CodexState, message: JsonObject) -> Step:
    method = text(message.get("method"))
    if method is None:
        return _on_response(state, message) if "id" in message else (state, [], [])
    params = obj(message.get("params"))
    if "id" in message:
        return _on_server_request(state, message.get("id"), method, params)
    return _on_notification(state, method, params)


def reduce(state: CodexState, message: JsonObject) -> Step:
    """Translate one JSON-RPC message from Codex into signals and replies."""
    return _release(_translate(state, message))


def _answers(params: JsonObject, said: str) -> JsonObject:
    answers: JsonObject = {}
    for question in items(params.get("questions")):
        given: list[Json] = [said]
        answers[text(obj(question).get("id")) or ""] = {"answers": given}
    return {"answers": answers}


def _decision_result(entry: JsonObject, decision: Decision | Timeout) -> JsonObject:
    method = entry.get("method")
    params = obj(entry.get("params"))
    if method == USER_INPUT:
        match decision:
            case Answer(said) | Deny(said):
                return _answers(params, said)
            case Allow():
                return _answers(params, "allow")
            case Timeout():
                return _answers(params, NO_ANSWER)
    allowed = isinstance(decision, Allow)
    if method == PERMISSIONS_APPROVAL:
        granted: Json = params.get("permissions") if allowed else {}
        return {"permissions": granted}
    return {"decision": "accept" if allowed else "decline"}


def _answer_text(params: JsonObject, decision: Decision | Timeout) -> str:
    match decision:
        case Answer(said) | Deny(said):
            given = said
        case Allow():
            given = "allow"
        case Timeout():
            return NO_ANSWER
    asked = [text(obj(q).get("title")) or "" for q in items(params.get("questions"))]
    return f"The user answered your question ({' / '.join(asked)}): {given}"


def _refusal(decision: Deny) -> str:
    return f"The caller refused that request: {decision.reason}"


def reply(
    state: CodexState, handle: str, decision: Decision | Timeout, tag: str
) -> Step:
    """Answer one of Codex's requests; Written(tag) follows once Codex has it.

    A JSON-RPC request gets a response. A question Codex asked in a message
    gets its answer as input to the turn.

    Codex's refusal carries no reason, so the caller's reason goes first as
    input and is saved until Codex takes it, so a restart sends it again. The
    refusal is held until Codex has the reason, since a model given the
    refusal first answers before the reason arrives, and the caller's answer
    counts as written once the refusal has gone. Holding it also keeps the
    refusal behind the checkpoint that saves the reason: the supervisor
    handles that checkpoint before it reads Codex's reply to the reason.

    A refusal for a request this process never saw, such as one from before
    a restart, still sends the reason; any other answer to such a request is
    reported written at once, since nothing waits for it.
    """
    entry = state.requests.get(handle)
    if entry is None:
        if isinstance(decision, Deny):
            return _reason(state, _refusal(decision), tag)
        return state, [Written(tag)], []
    remaining = {h: r for h, r in state.requests.items() if h != handle}
    state = replace(state, requests=remaining)
    params = obj(entry.get("params"))
    if entry.get("method") == ASYNC_QUESTION:
        return _answer(state, _answer_text(params, decision), tag)
    response = _respond(entry.get("id"), _decision_result(entry, decision))
    if isinstance(decision, Deny) and entry.get("method") != USER_INPUT:
        hold = f"{HELD_PREFIX}{handle}"
        state = replace(state, held={**state.held, hold: (response, tag)})
        return _reason(state, _refusal(decision), hold)
    return state, [], [(response, tag)]


def _reason(state: CodexState, said: str, tag: str) -> Step:
    """Save a refusal reason for a restart, then send it as input."""
    state = replace(state, reasons={**state.reasons, tag: said})
    return _then((state, [_saving(state)], []), _answer(state, said, tag))


@dataclass(frozen=True, slots=True)
class CodexLaunch:
    """How to start Codex for one run."""

    executable: str
    folder: Path
    cwd: Path
    env: dict[str, str]
    model: str | None = None
    effort: str | None = None
    ask_approvals: bool = False
    checkpoints: JsonObject = field(default_factory=dict)
    accounted: Usage = field(default_factory=Usage)


def thread_settings(launch: CodexLaunch) -> JsonObject:
    """Return the settings a thread opens with.

    The sandbox is the same in both approval modes; only the approval policy
    follows the run's `--approvals` setting.
    """
    settings: JsonObject = {
        "cwd": str(launch.cwd),
        "approvalPolicy": "untrusted" if launch.ask_approvals else "never",
        "sandbox": SANDBOX,
        "developerInstructions": CHILD_NOTE,
    }
    if launch.model:
        settings["model"] = launch.model
    return settings


def version_warning(executable: str) -> tuple[str | None, str | None]:
    """Return Codex's version and a warning when it is outside the tested set."""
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
    found = words[-1] if words else None
    if found is None or not found.startswith(TESTED_VERSION + "."):
        return found, f"Codex {found} is outside the tested version {TESTED_VERSION}"
    return found, None


class CodexSession:
    """A Codex thread that implements the vendor port."""

    def __init__(
        self, launch: CodexLaunch, start: TransportFactory = ProcessTransport
    ) -> None:
        """Prepare a session; nothing runs until `open`."""
        self._launch = launch
        self._start = start
        self._transport: Transport | None = None
        self._pump: Pump | None = None
        self._inputs: list[Callable[[CodexState], Step]] = []
        mark, unreported = baseline(launch.checkpoints, launch.accounted)
        self._state = CodexState(
            pid=0,
            cwd=str(launch.cwd),
            opening=Prompt(""),
            thread_settings=thread_settings(launch),
            effort=launch.effort,
            ask_approvals=launch.ask_approvals,
            mark=mark,
            used=unreported,
            accounted=launch.accounted,
        )
        self._state = restore(self._state, launch.checkpoints)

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
        if self._state.failed:
            pipe.close()
        return signals

    def _take_input(self, step: Callable[[CodexState], Step]) -> None:
        """Apply a caller's input once the caller has taken every signal so far.

        One Codex reply can report several signals, such as a cleared record
        and then the turn's end. An input taken between them would act on a
        state the caller has not seen yet: a message could start a turn that
        the old turn's end then marks idle. So inputs wait, in order, until
        the caller has handled every signal already reported.
        """
        self._inputs.append(step)
        self._take_inputs()

    def _take_inputs(self) -> None:
        pump = self._pump
        while self._inputs and pump is not None and not pump.holds_signals():
            step = self._inputs.pop(0)
            self._queue(self._apply(step(self._state)))

    def _queue(self, signals: list[Signal]) -> None:
        if self._pump is not None:
            for signal in signals:
                self._pump.add(signal)

    def open(self, opening: Opening) -> None:
        """Start the app server; the thread and first turn follow its replies."""
        launch = self._launch
        argv = [launch.executable, "app-server"]
        self._transport = self._start(argv, launch.env, launch.cwd, launch.folder)
        self._pump = Pump(self._transport, self._take)
        self._state = replace(self._state, pid=self._transport.pid, opening=opening)
        self._queue(self._apply(begin(self._state)))

    def deliver(self, said: str, tag: str) -> bool:
        """Hand the helper a message; Written(tag) follows once Codex takes it."""
        if self._pipe().writes_settled() and self._pipe().exit_code() is not None:
            return False
        self._take_input(lambda state: deliver(state, said, tag))
        return True

    def reply(self, handle: str, decision: Decision | Timeout, tag: str) -> bool:
        """Queue the answer to Codex's request; Written(tag) follows once sent."""
        self._take_input(lambda state: reply(state, handle, decision, tag))
        return True

    def interrupt(self) -> None:
        """Ask Codex to end its turn."""
        self._queue(self._apply(interrupt(self._state)))

    def close(self) -> None:
        """End Codex and its process tree."""
        if self._transport is not None:
            self._transport.close()

    def next_signal(self, timeout: float) -> Signal | None:
        """Return the next signal from Codex, waiting at most `timeout`.

        The pump reads Codex's output to the end before reporting its exit.
        """
        if self._pump is None:
            msg = "the session is not open"
            raise VendorStartError(msg)
        self._take_inputs()
        return self._pump.next_signal(timeout)

    def _take(self, received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [] if received.tag == RPC_TAG else [received]
        return self._apply(reduce(self._state, received))
