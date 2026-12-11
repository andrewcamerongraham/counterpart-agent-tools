# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The events a run reports to its caller, and their one wire serializer."""

from dataclasses import dataclass, field

from counterpart_delegate.jsonv import Json, JsonObject, obj


class EventError(ValueError):
    """A wire record is not a valid event."""


@dataclass(frozen=True, slots=True)
class Usage:
    """Token counts reported by a vendor."""

    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    thinking: int = 0

    def plus(self, other: Usage) -> Usage:
        """Return the sum of two counts."""
        return Usage(
            self.input + other.input,
            self.output + other.output,
            self.cache_read + other.cache_read,
            self.cache_write + other.cache_write,
            self.thinking + other.thinking,
        )

    def to_json(self) -> JsonObject:
        """Return the wire form."""
        return {
            "input": self.input,
            "output": self.output,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "thinking": self.thinking,
        }

    @staticmethod
    def from_json(value: Json) -> Usage:
        """Read the wire form; a missing count is zero.

        Raises:
            EventError: The value is not an object, or a count is not an integer.
        """
        if not isinstance(value, dict):
            msg = "usage is not an object"
            raise EventError(msg)
        counts: list[int] = []
        for key in ("input", "output", "cache_read", "cache_write", "thinking"):
            count = value.get(key, 0)
            if isinstance(count, bool) or not isinstance(count, int):
                msg = f"usage {key} is not an integer"
                raise EventError(msg)
            counts.append(count)
        return Usage(*counts)


@dataclass(frozen=True, slots=True)
class TurnDone:
    """The helper ended a turn."""

    text: str
    usage: Usage
    usage_total: Usage
    error: str = ""


@dataclass(frozen=True, slots=True)
class Question:
    """The helper asks the caller."""

    qid: str
    text: str
    options: list[str] = field(default_factory=list)
    replaces: str | None = None


@dataclass(frozen=True, slots=True)
class Approval:
    """The vendor asks permission for a tool call."""

    qid: str
    text: str
    options: list[str]
    detail: JsonObject
    replaces: str | None = None


@dataclass(frozen=True, slots=True)
class RequestCancelled:
    """A request was withdrawn before anyone answered it; `request` is its text."""

    qid: str
    request: str


@dataclass(frozen=True, slots=True)
class Interrupted:
    """A crash cut off a turn."""

    text: str


@dataclass(frozen=True, slots=True)
class Resumed:
    """The supervisor restarted and resumed the vendor session."""

    restarts: int


@dataclass(frozen=True, slots=True)
class Stalled:
    """The helper is busy but its vendor has been silent."""

    silent_seconds: float
    text: str


@dataclass(frozen=True, slots=True)
class Delivered:
    """The vendor accepted an inbox message."""

    inbox_seq: int
    while_busy: bool


@dataclass(frozen=True, slots=True)
class Note:
    """Information from the helper or the supervisor."""

    text: str


@dataclass(frozen=True, slots=True)
class RunWarning:
    """A condition the caller should know about."""

    text: str


@dataclass(frozen=True, slots=True)
class Answered:
    """A caller answered a request."""

    qid: str
    text: str


@dataclass(frozen=True, slots=True)
class Exited:
    """The vendor ended the run."""

    code: int


@dataclass(frozen=True, slots=True)
class RunError:
    """The run failed."""

    detail: str


@dataclass(frozen=True, slots=True)
class Stopped:
    """A caller stopped the run."""


type Event = (
    TurnDone
    | Question
    | Approval
    | RequestCancelled
    | Interrupted
    | Resumed
    | Stalled
    | Delivered
    | Note
    | RunWarning
    | Answered
    | Exited
    | RunError
    | Stopped
)

TERMINAL_KINDS = frozenset({"exited", "error", "stopped"})


def _reply_fields(qid: str, text: str, options: list[str]) -> JsonObject:
    shown: list[Json] = list(options)
    return {"qid": qid, "text": text, "options": shown}


type RequestEvent = Question | Approval | RequestCancelled | Answered
type TurnEvent = TurnDone | Delivered | Interrupted | Stalled | Note
type LifeEvent = Resumed | RunWarning | Exited | RunError | Stopped


def _encode_request(event: RequestEvent) -> JsonObject:
    match event:
        case Question(qid, text, options, replaces):
            fields = {"kind": "question", **_reply_fields(qid, text, options)}
            return fields if replaces is None else {**fields, "replaces": replaces}
        case Approval(qid, text, options, detail, replaces):
            fields = {"kind": "approval", **_reply_fields(qid, text, options)}
            fields["detail"] = dict(detail)
            return fields if replaces is None else {**fields, "replaces": replaces}
        case RequestCancelled(qid, request):
            return {"kind": "request_cancelled", "qid": qid, "request": request}
        case Answered(qid, text):
            return {"kind": "answered", "qid": qid, "text": text}


def _encode_turn(event: TurnEvent) -> JsonObject:
    match event:
        case TurnDone(text, usage, total, error):
            return {
                "kind": "turn_done",
                "text": text,
                "usage": usage.to_json(),
                "usage_total": total.to_json(),
                "error": error,
            }
        case Delivered(seq, busy):
            return {"kind": "delivered", "inbox_seq": seq, "while_busy": busy}
        case Interrupted(text):
            return {"kind": "interrupted", "text": text}
        case Stalled(silent, text):
            return {"kind": "stalled", "silent_seconds": silent, "text": text}
        case Note(text):
            return {"kind": "note", "text": text}


def _encode_life(event: LifeEvent) -> JsonObject:
    match event:
        case Resumed(restarts):
            return {"kind": "resumed", "restarts": restarts}
        case RunWarning(text):
            return {"kind": "warning", "text": text}
        case Exited(code):
            return {"kind": "exited", "code": code}
        case RunError(detail):
            return {"kind": "error", "detail": detail}
        case Stopped():
            return {"kind": "stopped"}


def encode(event: Event) -> JsonObject:
    """Return the wire record of an event, its kind included."""
    match event:
        case Question() | Approval() | RequestCancelled() | Answered():
            return _encode_request(event)
        case TurnDone() | Delivered() | Interrupted() | Stalled() | Note():
            return _encode_turn(event)
        case Resumed() | RunWarning() | Exited() | RunError() | Stopped():
            return _encode_life(event)


class _Fields:
    """Typed reads of one wire record that refuse a missing or wrong field."""

    def __init__(self, raw: JsonObject) -> None:
        self.raw = raw

    def _get(self, key: str) -> Json:
        if key not in self.raw:
            msg = f"missing field {key!r}"
            raise EventError(msg)
        return self.raw[key]

    def text(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str):
            msg = f"field {key!r} is not a string"
            raise EventError(msg)
        return value

    def optional_text(self, key: str) -> str | None:
        return self.text(key) if key in self.raw else None

    def integer(self, key: str) -> int:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            msg = f"field {key!r} is not an integer"
            raise EventError(msg)
        return value

    def number(self, key: str) -> float:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            msg = f"field {key!r} is not a number"
            raise EventError(msg)
        return float(value)

    def flag(self, key: str) -> bool:
        value = self._get(key)
        if not isinstance(value, bool):
            msg = f"field {key!r} is not a boolean"
            raise EventError(msg)
        return value

    def strings(self, key: str) -> list[str]:
        value = self._get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            msg = f"field {key!r} is not a list of strings"
            raise EventError(msg)
        return [v for v in value if isinstance(v, str)]

    def mapping(self, key: str) -> JsonObject:
        value = self._get(key)
        if not isinstance(value, dict):
            msg = f"field {key!r} is not an object"
            raise EventError(msg)
        return dict(obj(value))


def _decode_request(kind: str, f: _Fields) -> Event | None:
    match kind:
        case "question":
            return Question(
                f.text("qid"),
                f.text("text"),
                f.strings("options"),
                f.optional_text("replaces"),
            )
        case "approval":
            return Approval(
                f.text("qid"),
                f.text("text"),
                f.strings("options"),
                f.mapping("detail"),
                f.optional_text("replaces"),
            )
        case "request_cancelled":
            return RequestCancelled(f.text("qid"), f.text("request"))
        case "answered":
            return Answered(f.text("qid"), f.text("text"))
        case _:
            return None


def _decode_turn(kind: str, f: _Fields) -> Event | None:
    match kind:
        case "turn_done":
            return TurnDone(
                f.text("text"),
                Usage.from_json(f.mapping("usage")),
                Usage.from_json(f.mapping("usage_total")),
                f.text("error"),
            )
        case "delivered":
            return Delivered(f.integer("inbox_seq"), f.flag("while_busy"))
        case "interrupted":
            return Interrupted(f.text("text"))
        case "stalled":
            return Stalled(f.number("silent_seconds"), f.text("text"))
        case "note":
            return Note(f.text("text"))
        case _:
            return None


def _decode_life(kind: str, f: _Fields) -> Event | None:
    match kind:
        case "resumed":
            return Resumed(f.integer("restarts"))
        case "warning":
            return RunWarning(f.text("text"))
        case "exited":
            return Exited(f.integer("code"))
        case "error":
            return RunError(f.text("detail"))
        case "stopped":
            return Stopped()
        case _:
            return None


def decode(raw: JsonObject) -> Event:
    """Read one wire record; mailbox fields such as seq and ts are ignored.

    Raises:
        EventError: The kind is unknown or a required field is missing or wrong.
    """
    f = _Fields(raw)
    kind = f.text("kind")
    for read in (_decode_request, _decode_turn, _decode_life):
        event = read(kind, f)
        if event is not None:
            return event
    msg = f"unknown event kind {kind!r}"
    raise EventError(msg)
