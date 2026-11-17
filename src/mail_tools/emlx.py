"""Read message files (.emlx) from Apple Mail's store.

An .emlx file is a byte count on the first line, that many bytes of RFC 822
message, then a property list. A .partial.emlx keeps its attachments outside
the file, in a sibling Attachments/<row id>/<MIME part number>/ directory;
the part's headers remain, with an X-Apple-Content-Length header and no body.
"""

from __future__ import annotations

import base64
import email
import logging
from collections.abc import Iterator
from email.header import decode_header, make_header
from email.message import Message as EmailMessage
from pathlib import Path

from .store import MailError, MailStore, Message

SUFFIXES = (".emlx", ".partial.emlx")
PLACEHOLDER_HEADER = "X-Apple-Content-Length"

logger = logging.getLogger(__name__)


def load_eml(store: MailStore, message: Message) -> bytes:
    """Return a message as complete RFC 822 bytes, attachments included."""
    path = find_emlx(store.root, message)
    raw = read_emlx(path)
    if not path.name.endswith(".partial.emlx"):
        return raw
    parsed = email.message_from_bytes(raw)
    attachments_dir = path.parent.parent / "Attachments" / str(message.id)
    for number in restore_attachments(parsed, attachments_dir):
        logger.warning("message %d: part %s is not on disk", message.id, number)
    return parsed.as_bytes()


def load_raw(store: MailStore, message: Message) -> bytes:
    """Return a message's RFC 822 bytes as stored, attachments not restored.

    Enough for headers and body text, and cheaper than load_eml.
    """
    return read_emlx(find_emlx(store.root, message))


def find_emlx(root: Path, message: Message) -> Path:
    """Locate a message's file under the Mail store's V<n> directory.

    Mailbox "A/B C" of an account is <root>/<account uuid>/A.mbox/B C.mbox/,
    which holds one <uuid>/Data directory. Messages are sharded below that by
    the digits of row ID // 1000, reversed: 347852 is in Data/7/4/3/Messages.
    """
    box = message.mailbox
    box_dir = root / box.account.uuid
    for part in box.path.split("/"):
        box_dir /= f"{part}.mbox"
    thousands = message.id // 1000
    shard = Path(*reversed(str(thousands))) if thousands else Path()
    for data_dir in sorted(box_dir.glob("*/Data")):
        for suffix in SUFFIXES:
            path = data_dir / shard / "Messages" / f"{message.id}{suffix}"
            if path.is_file():
                return path
    raise MailError(
        f"Message {message.id} has no file in {box.path}; Mail may not have"
        " downloaded it"
    )


def read_emlx(path: Path) -> bytes:
    """Return the RFC 822 bytes of an .emlx file, without the trailing plist."""
    data = path.read_bytes()
    first_line, _, rest = data.partition(b"\n")
    try:
        length = int(first_line)
    except ValueError:
        raise MailError(f"{path} is not an .emlx file") from None
    return rest[:length]


def restore_attachments(parsed: EmailMessage, attachments_dir: Path) -> list[str]:
    """Fill in the bodies a .partial.emlx leaves out.

    Returns the part numbers whose files were not found. Over IMAP, Mail may
    not have downloaded even the text parts.
    """
    missing = []
    for number, part in _numbered_parts(parsed):
        if PLACEHOLDER_HEADER not in part:
            continue
        body = part.get_payload()
        if not _is_embedded_message(part) and not _is_blank(body):
            continue
        part_dir = attachments_dir / number
        files = (
            [f for f in part_dir.iterdir() if f.is_file()] if part_dir.is_dir() else []
        )
        if len(files) != 1:
            missing.append(number)
            continue
        content = files[0].read_bytes()
        del part[PLACEHOLDER_HEADER]
        if _is_embedded_message(part):
            # message/rfc822 may not be base64-encoded; attach it parsed.
            part.set_payload([email.message_from_bytes(content)])
        else:
            del part["Content-Transfer-Encoding"]
            part["Content-Transfer-Encoding"] = "base64"
            part.set_payload(base64.encodebytes(content).decode("ascii"))
    return missing


def save_attachments(parsed: EmailMessage, dest: Path) -> list[Path]:
    """Write every named MIME part of a message into `dest`."""
    saved: list[Path] = []
    for part in parsed.walk():
        filename = part.get_filename()
        if not filename or part.get_content_maintype() == "multipart":
            continue
        if _is_embedded_message(part):
            content = b"".join(child.as_bytes() for child in _children(part))
        else:
            content = part.get_payload(decode=True)
        dest.mkdir(parents=True, exist_ok=True)
        path = _unused_path(dest, _safe_name(filename))
        path.write_bytes(content if isinstance(content, bytes) else b"")
        saved.append(path)
    return saved


def _numbered_parts(
    parsed: EmailMessage, prefix: str = ""
) -> Iterator[tuple[str, EmailMessage]]:
    """Yield (IMAP-style part number, part) for every non-container part.

    Parts of a multipart are numbered from 1 and nest with dots ("1.2"). An
    embedded message is yielded itself; its own parts follow only when it is
    stored inline rather than as a placeholder.
    """
    if _is_embedded_message(parsed):
        yield prefix or "1", parsed
        if PLACEHOLDER_HEADER not in parsed:
            for embedded in _children(parsed):
                if embedded.get_content_maintype() == "multipart":
                    yield from _numbered_parts(embedded, prefix)
    elif parsed.get_content_maintype() == "multipart":
        for index, part in enumerate(_children(parsed), start=1):
            number = f"{prefix}.{index}" if prefix else str(index)
            yield from _numbered_parts(part, number)
    else:
        yield prefix or "1", parsed


def _children(part: EmailMessage) -> list[EmailMessage]:
    """Sub-parts of a multipart, or the one message inside a message/rfc822."""
    payload = part.get_payload()
    if not isinstance(payload, list):
        return []
    return [child for child in payload if isinstance(child, EmailMessage)]


def _is_embedded_message(part: EmailMessage) -> bool:
    return part.get_content_type() == "message/rfc822"


def _is_blank(body: object) -> bool:
    return isinstance(body, str) and not body.strip()


def _safe_name(filename: str) -> str:
    """Decode a MIME filename; drop folding and anything that could leave `dest`."""
    decoded = " ".join(str(make_header(decode_header(filename))).split())
    name = decoded.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name if name not in ("", ".", "..") else "attachment"


def _unused_path(dest: Path, name: str) -> Path:
    path = dest / name
    counter = 1
    while path.exists():
        path = dest / f"{Path(name).stem}-{counter}{Path(name).suffix}"
        counter += 1
    return path
