"""Wire protocol: newline-delimited JSON (NDJSON) over a TCP byte stream.

TCP delivers an ordered *byte stream* with no message boundaries, so every
message is one JSON object on one line, terminated by b"\\n". json.dumps()
escapes newlines inside strings, so a raw b"\\n" can only ever be a delimiter.

FrameDecoder works on BYTES (not str) and decodes UTF-8 only once a complete
line is available. Decoding per recv() chunk is a classic bug: a multi-byte
character split across two reads cannot be decoded.
"""
import json
import re

MAX_LINE_BYTES = 4096      # hard cap on one frame (protects server memory)
MAX_TEXT_CHARS = 1000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
RESERVED_NAMES = {"server", "admin", "system"}
CLIENT_TYPES = {"join", "msg", "dm", "users", "ping", "leave"}


class ProtocolError(Exception):
    """Client sent something invalid. Recoverable: reply with an error frame."""


class FrameTooLong(ProtocolError):
    """A frame exceeded MAX_LINE_BYTES. Not recoverable: close the connection."""


class FrameDecoder:
    """Accumulates raw bytes and yields complete lines (without the newline)."""

    def __init__(self, max_line=MAX_LINE_BYTES):
        self.max_line = max_line
        self._buf = bytearray()

    def feed(self, data):
        self._buf.extend(data)
        lines = []
        while True:
            i = self._buf.find(b"\n")
            if i < 0:
                break
            line = bytes(self._buf[:i])
            del self._buf[: i + 1]
            if len(line) > self.max_line:
                raise FrameTooLong("frame too long")
            if line.strip():
                lines.append(line)
        if len(self._buf) > self.max_line:      # no newline yet, already too big
            raise FrameTooLong("frame too long")
        return lines

    @property
    def pending(self):
        """Bytes received but not yet part of a complete frame."""
        return len(self._buf)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


def parse_line(line, allowed=CLIENT_TYPES):
    """bytes -> dict. Raises ProtocolError for anything malformed."""
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError:
        raise ProtocolError("invalid UTF-8")
    try:
        obj = json.loads(text)
    except ValueError:
        raise ProtocolError("invalid JSON")
    if not isinstance(obj, dict):
        raise ProtocolError("message must be a JSON object")
    if obj.get("type") not in allowed:
        raise ProtocolError("unknown or missing type")
    return obj


def validate_username(name):
    if not isinstance(name, str) or not USERNAME_RE.match(name):
        raise ProtocolError("username must be 1-20 chars: letters, digits, _ or -")
    if name.lower() in RESERVED_NAMES:
        raise ProtocolError("username is reserved")
    return name


def validate_text(text):
    if not isinstance(text, str):
        raise ProtocolError("text must be a string")
    text = "".join(ch for ch in text if ch.isprintable()).strip()
    if not text:
        raise ProtocolError("text is empty")
    if len(text) > MAX_TEXT_CHARS:
        raise ProtocolError(f"text too long (max {MAX_TEXT_CHARS} chars)")
    return text
