"""Small Unix-style tools for Apple Mail."""

from importlib.metadata import PackageNotFoundError, version

from .actions import create_draft, flag_messages, move_messages, open_message
from .emlx import find_emlx, load_eml, load_raw, read_emlx, save_attachments
from .render import render_message
from .store import Account, Mailbox, MailError, MailStore, Message

try:
    __version__ = version("apple-mail-tools")
except PackageNotFoundError:
    __version__ = "unknown"

__all__ = [
    "Account",
    "MailError",
    "MailStore",
    "Mailbox",
    "Message",
    "create_draft",
    "find_emlx",
    "flag_messages",
    "load_eml",
    "load_raw",
    "move_messages",
    "open_message",
    "read_emlx",
    "render_message",
    "save_attachments",
]
