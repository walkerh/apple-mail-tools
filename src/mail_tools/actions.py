"""Change messages by scripting Mail with AppleScript.

Mail's own store is never written to. Each function locates messages through
`first message of mailbox ... whose id is N`: on Exchange the row ID in the
Envelope Index is the AppleScript `id` of the message. One osascript call
handles all the messages of a mailbox.

The terminal needs Automation permission to control Mail.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from itertools import groupby
from urllib.parse import quote

from .store import FLAG_COLORS, Mailbox, MailError, Message

OSASCRIPT_TIMEOUT = 300  # seconds; the first lookup in a mailbox can take 10


def move_messages(messages: Iterable[Message], dest: Mailbox) -> list[str]:
    """Move messages to another mailbox of the same account.

    Returns a description of each failure. A moved message gets a new row ID;
    its RFC Message-ID is what stays the same.
    """
    messages = list(messages)
    for message in messages:
        if message.mailbox.account != dest.account:
            raise MailError(
                f"Message {message.id} is in account {message.mailbox.account.name},"
                f" not {dest.account.name}"
            )
    target = _mailbox_reference(dest)
    return _for_each_message(messages, [f"move m to {target}"])


def flag_messages(
    messages: Iterable[Message],
    *,
    flag: str | None = None,
    clear: bool = False,
    read: bool | None = None,
) -> list[str]:
    """Set or clear the flag, and/or the read status, of messages.

    `flag` is a colour from FLAG_COLORS. Returns a description of each failure.
    """
    statements = []
    if clear:
        statements.append("set flag index of m to -1")
    elif flag is not None:
        statements.append(f"set flag index of m to {FLAG_COLORS.index(flag)}")
    if read is not None:
        statements.append(f"set read status of m to {str(read).lower()}")
    return _for_each_message(messages, statements)


def open_message(message: Message) -> None:
    """Show a message in Mail, found by its RFC Message-ID."""
    if not message.message_id:
        raise MailError(f"Message {message.id} has no Message-ID to open it by")
    url = "message://" + quote(f"<{message.message_id.strip('<>')}>", safe="")
    result = subprocess.run(["open", url], capture_output=True, text=True)
    if result.returncode != 0:
        raise MailError(f"Cannot open message {message.id}: {result.stderr.strip()}")


# Helpers


def _for_each_message(messages: Iterable[Message], statements: list[str]) -> list[str]:
    """Run AppleScript statements on each message `m`; return the failures."""
    failures: list[str] = []
    if not statements:
        return failures
    ordered = sorted(messages, key=lambda message: message.mailbox.id)
    for _, group in groupby(ordered, key=lambda message: message.mailbox.id):
        batch = list(group)
        output = _run_osascript(_batch_script(batch, statements))
        failures += [f"message {line}" for line in output.splitlines() if line]
    return failures


def _batch_script(batch: list[Message], statements: list[str]) -> str:
    """AppleScript that applies statements to every message of one mailbox.

    The script returns one "<id>: <error>" line per message that failed.
    """
    row_ids = ", ".join(str(message.id) for message in batch)
    body = "\n".join(f"            {statement}" for statement in statements)
    return f"""\
tell application "Mail"
    set box to {_mailbox_reference(batch[0].mailbox)}
    set failures to {{}}
    repeat with rowRef in {{{row_ids}}}
        set rowId to contents of rowRef
        try
            set m to first message of box whose id is rowId
{body}
        on error problem
            set end of failures to (rowId as text) & ": " & problem
        end try
    end repeat
    set AppleScript's text item delimiters to linefeed
    return failures as text
end tell
"""


def _mailbox_reference(box: Mailbox) -> str:
    return f"mailbox {_quoted(box.path)} of account id {_quoted(box.account.uuid)}"


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _run_osascript(script: str) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=OSASCRIPT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise MailError("Mail did not respond to AppleScript in time") from None
    if result.returncode != 0:
        raise MailError(f"AppleScript failed: {result.stderr.strip()}")
    return result.stdout.strip()
