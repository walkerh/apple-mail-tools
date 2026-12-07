"""Change messages and create drafts by scripting Mail with AppleScript.

Mail's own store is never written to. Existing messages are located through
`first message of mailbox ... whose id is N`: the row ID in the Envelope
Index is the AppleScript `id` of the message (verified on Exchange; other
account types are assumed to match). One osascript call
handles all the messages of a mailbox. Nothing here sends or deletes mail.

The terminal needs Automation permission to control Mail.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from itertools import groupby
from pathlib import Path
from urllib.parse import quote

from .store import FLAG_COLORS, Account, Mailbox, MailError, Message

OSASCRIPT_TIMEOUT = 300  # seconds; the first lookup in a mailbox can take 10


def move_messages(messages: Iterable[Message], dest: Mailbox) -> dict[int, str]:
    """Move messages to another mailbox of the same account.

    Returns {row ID: error} for the messages that failed. A moved message
    gets a new row ID; its RFC Message-ID is what stays the same.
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
) -> dict[int, str]:
    """Set or clear the flag, and/or the read status, of messages.

    `flag` is a colour from FLAG_COLORS. Returns {row ID: error} for the
    messages that failed.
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


def create_draft(
    account: Account,
    *,
    subject: str = "",
    body: str = "",
    html: bool = False,
    to: Sequence[str] = (),
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    attachments: Sequence[Path] = (),
) -> None:
    """Save a new message in the account's Drafts mailbox. Never sends it.

    Mail adds the account's signature, and whatever it adds to every new
    message (such as a Bcc to self). With `html`, the body is HTML source.
    """
    paths = [path.resolve() for path in attachments]
    for path in paths:
        if not path.is_file():
            raise MailError(f"No such attachment: {path}")
    # The body goes through a file: it may be large, and it keeps arbitrary
    # text out of the script itself.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt") as file:
        file.write(body)
        file.flush()
        script = _draft_script(
            account, subject, Path(file.name), html, to, cc, bcc, paths
        )
        _run_osascript(script)


def create_reply(
    message: Message, *, body: str = "", quote: str = "", reply_all: bool = False
) -> None:
    """Save a reply to a message in the account's Drafts. Never sends it.

    Mail sets the recipients, subject, threading headers and Bcc-to-self.
    Writing the body drops Mail's own quote of the original, so the caller
    supplies `quote` (see render.quote_original). The draft is the body,
    then the account's signature, then the quote, as Mail lays out a reply.
    """
    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for name, text in (("body", body.rstrip()), ("quote", quote)):
            if text:
                files[name] = Path(tmp) / f"{name}.txt"
                files[name].write_text(text, encoding="utf-8")
        _run_osascript(_reply_script(message, files, reply_all))


# Helpers


def _draft_script(
    account: Account,
    subject: str,
    body_file: Path,
    html: bool,
    to: Sequence[str],
    cc: Sequence[str],
    bcc: Sequence[str],
    attachments: Sequence[Path],
) -> str:
    """AppleScript that composes a message and closes its window, saving it.

    The window has to exist: Mail never releases a compose object that was
    created invisible. Closing it is also what saves the draft: an explicit
    `save` returns before an attachment is stored, and closing after that
    loses the draft. If some other window is frontmost, the compose window
    is left open rather than risk closing the wrong one.
    """
    subject = " ".join(subject.split())
    lines: list[str] = [f"set {'html content' if html else 'content'} to bodyText"]
    for kind, addresses in (("to", to), ("cc", cc), ("bcc", bcc)):
        for address in addresses:
            lines.append(
                f"make new {kind} recipient at end of {kind} recipients"
                f" with properties {{address:{_quoted(address)}}}"
            )
    for path in attachments:
        lines.append(
            "make new attachment with properties"
            f" {{file name:(POSIX file {_quoted(str(path))})}}"
            " at after the last paragraph of content"
        )
    statements = "\n".join(f"            {line}" for line in lines)
    title = _quoted(subject or "New Message")
    properties = f"{{subject:{_quoted(subject)}, visible:true}}"
    return f"""\
set bodyText to read POSIX file {_quoted(str(body_file))} as «class utf8»
tell application "Mail"
    set acct to account id {_quoted(account.uuid)}
    set senderAddress to item 1 of (get email addresses of acct)
    set senderText to (get full name of acct) & " <" & senderAddress & ">"
    set d to make new outgoing message with properties {properties}
    try
        tell d
            set sender to senderText
{statements}
        end tell
    on error problem number code
        if name of window 1 is {title} then close window 1 saving no
        error problem number code
    end try
    if name of window 1 is {title} then
        close window 1 saving yes
    else
        save d
    end if
end tell
"""


def _reply_script(message: Message, files: dict[str, Path], reply_all: bool) -> str:
    """AppleScript that writes a reply and saves it by closing its window.

    Unlike a new draft, a reply is discarded by `close window 1 saving yes`
    alone: it needs an explicit `save` first. Mail's signature is cleared
    and written between the body and the quote, since Mail would otherwise
    append it after the quote. The pauses are those the reply was verified
    with; Mail needs time to fill in the compose window.
    """
    reads = "\n".join(
        f"set {name}Text to read POSIX file {_quoted(str(path))} as «class utf8»"
        if (path := files.get(name))
        else f'set {name}Text to ""'
        for name in ("body", "quote")
    )
    box = _mailbox_reference(message.mailbox)
    every = " with reply to all" if reply_all else ""
    return f"""\
{reads}
tell application "Mail"
    set m to first message of {box} whose id is {message.id}
    set r to reply m opening window yes{every}
    delay 2
    set title to subject of r
    try
        set signatureText to ""
        try
            set signatureText to content of (message signature of r) & linefeed
        end try
        set message signature of r to missing value
        if bodyText is not "" then set bodyText to bodyText & linefeed & linefeed
        set content of r to bodyText & signatureText & quoteText
        delay 1
        save r
        delay 5
    on error problem number code
        if name of window 1 is title then close window 1 saving no
        error problem number code
    end try
    if name of window 1 is title then close window 1 saving yes
end tell
"""


def _for_each_message(
    messages: Iterable[Message], statements: list[str]
) -> dict[int, str]:
    """Run AppleScript statements on each message `m`; return the failures."""
    failures: dict[int, str] = {}
    if not statements:
        return failures
    ordered = sorted(messages, key=lambda message: message.mailbox.id)
    for _, group in groupby(ordered, key=lambda message: message.mailbox.id):
        batch = list(group)
        output = _run_osascript(_batch_script(batch, statements))
        for line in filter(None, output.splitlines()):
            row_id, _, problem = line.partition(": ")
            failures[int(row_id)] = problem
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
