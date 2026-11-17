"""Small Unix-style tools for Apple Mail."""

from importlib.metadata import PackageNotFoundError, version

from .emlx import find_emlx, load_eml, read_emlx, save_attachments
from .store import Account, Mailbox, MailError, MailStore, Message

try:
    __version__ = version("mail-tools")
except PackageNotFoundError:
    __version__ = "unknown"

__all__ = [
    "Account",
    "MailError",
    "MailStore",
    "Mailbox",
    "Message",
    "find_emlx",
    "load_eml",
    "read_emlx",
    "save_attachments",
]
