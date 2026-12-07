"""Console scripts: mail-folders, mail-ls, mail-fetch, mail-show, mail-mv,
mail-flag, mail-open, mail-draft, mail-reply, mail-help."""

from __future__ import annotations

import email
import json
import logging
import os
import sys
import time as time_module
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import TextIO

from . import __version__
from .actions import (
    create_draft,
    create_reply,
    flag_messages,
    move_messages,
    open_message,
)
from .emlx import load_eml, load_raw, save_attachments
from .render import quote_original, render_message
from .store import (
    FLAG_COLORS,
    SORTS,
    Account,
    Mailbox,
    MailError,
    MailStore,
    Message,
)

NEW_ID_TIMEOUT = 15  # seconds to wait for Mail to record a moved message
ACCOUNT_ENV = "APPLE_MAIL_TOOLS_ACCOUNT"
DEFAULT_MAILBOX = "Inbox"

FOLDER_COLUMNS = ("account", "mailbox", "total", "unread")
MESSAGE_COLUMNS = ("id", "date", "read", "flag", "from", "subject", "mailbox")


# Entry points


def mail_folders(argv: list[str] | None = None) -> int:
    """List mailboxes with their full nested paths and message counts."""
    parser = make_parser("List Apple Mail mailboxes with message counts.")
    add_account_argument(parser)
    add_json_argument(parser)
    return run(parser, argv, list_folders)


def mail_ls(argv: list[str] | None = None) -> int:
    """List messages in a mailbox, newest first."""
    parser = make_parser(
        "List messages in an Apple Mail mailbox. Prints TSV with the message"
        " ID in column 1; pipe it to mail-fetch - to fetch what was listed."
    )
    add_account_argument(parser)
    where = parser.add_mutually_exclusive_group()
    where.add_argument(
        "-m",
        "--mailbox",
        default=DEFAULT_MAILBOX,
        help="full mailbox path, e.g. 'Projects/Big Deal' (default: %(default)s)",
    )
    where.add_argument(
        "-A",
        "--all-mailboxes",
        action="store_true",
        help="search every mailbox in the account",
    )
    parser.add_argument(
        "-r", "--recursive", action="store_true", help="include sub-mailboxes"
    )
    parser.add_argument(
        "-n",
        "--limit",
        type=int,
        default=20,
        help="maximum number of messages; 0 for no limit (default: %(default)s)",
    )
    parser.add_argument(
        "--since",
        type=parse_when,
        metavar="WHEN",
        help="received on or after this date (YYYY-MM-DD) or local time"
        " (YYYY-MM-DDTHH:MM)",
    )
    parser.add_argument(
        "--until",
        type=parse_when,
        metavar="WHEN",
        help="received up to and including this date, or before this local time",
    )
    parser.add_argument(
        "--from",
        dest="sender",
        metavar="TEXT",
        help="sender name or address contains TEXT",
    )
    parser.add_argument("--subject", metavar="TEXT", help="subject contains TEXT")
    parser.add_argument("--unread", action="store_true", help="unread messages only")
    parser.add_argument("--flagged", action="store_true", help="flagged messages only")
    parser.add_argument(
        "--sort",
        choices=sorted(SORTS),
        default="date",
        help="sort key; date and size sort largest first (default: %(default)s)",
    )
    parser.add_argument("--reverse", action="store_true", help="reverse the sort")
    add_json_argument(parser)
    return run(parser, argv, list_messages)


def mail_fetch(argv: list[str] | None = None) -> int:
    """Write messages as .eml files and print the paths written."""
    parser = make_parser(
        "Write Apple Mail messages as .eml files named <ID>.eml and print each"
        " path written."
    )
    add_ids_argument(parser)
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path(),
        help="directory to write into (default: current directory)",
    )
    parser.add_argument(
        "--attachments",
        action="store_true",
        help="also extract attachments into <output-dir>/<ID>/",
    )
    return run(parser, argv, fetch_messages)


def mail_show(argv: list[str] | None = None) -> int:
    """Print messages as Markdown: headers, body text, attachment list."""
    parser = make_parser(
        "Render Apple Mail messages as Markdown: headers as YAML frontmatter,"
        " the body as text, and a list of attachments. Prints to stdout, with"
        " a blank line between messages."
    )
    add_ids_argument(parser)
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        help="write <ID>.md files into this directory and print their paths",
    )
    parser.add_argument(
        "-q",
        "--trim-quotes",
        action="store_true",
        help="leave out quoted replies and the earlier messages below them",
    )
    return run(parser, argv, show_messages)


def mail_mv(argv: list[str] | None = None) -> int:
    """Move messages to another mailbox, after showing what will move."""
    parser = make_parser(
        "Move Apple Mail messages to another mailbox. Shows the messages and"
        " asks before moving. A moved message gets a new ID; its Message-ID"
        " does not change."
    )
    parser.add_argument(
        "-t",
        "--target",
        required=True,
        metavar="MAILBOX",
        help="full path of the mailbox to move into",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true", help="move without asking first"
    )
    parser.add_argument(
        "-p",
        "--print-ids",
        action="store_true",
        help="print each moved message's new ID, in the order given",
    )
    add_write_arguments(parser)
    return run(parser, argv, move)


def mail_flag(argv: list[str] | None = None) -> int:
    """Flag messages, or change their flag colour or read status."""
    parser = make_parser(
        "Flag Apple Mail messages. With no options, flags them red. --read and"
        " --unread alone leave the flag as it is."
    )
    flag = parser.add_mutually_exclusive_group()
    flag.add_argument("--color", choices=FLAG_COLORS, help="flag with this colour")
    flag.add_argument("--clear", action="store_true", help="remove the flag")
    read = parser.add_mutually_exclusive_group()
    read.add_argument("--read", action="store_true", default=None, help="mark as read")
    read.add_argument(
        "--unread", dest="read", action="store_false", help="mark as unread"
    )
    add_write_arguments(parser)
    return run(parser, argv, flag_command)


def mail_open(argv: list[str] | None = None) -> int:
    """Show messages in Mail."""
    parser = make_parser("Open messages in Apple Mail.")
    add_ids_argument(parser)
    return run(parser, argv, open_messages)


def mail_draft(argv: list[str] | None = None) -> int:
    """Save a new message in Drafts. Never sends it."""
    parser = make_parser(
        "Create a draft in Apple Mail from text or HTML. The draft is saved in"
        " the account's Drafts mailbox and is never sent."
    )
    add_account_argument(parser)
    parser.add_argument(
        "body",
        nargs="?",
        default="-",
        metavar="FILE",
        help="file holding the message body (default: stdin)",
    )
    parser.add_argument("-s", "--subject", default="", help="subject line")
    for kind in ("to", "cc", "bcc"):
        parser.add_argument(
            f"--{kind}",
            action="append",
            default=[],
            metavar="ADDRESS",
            help=f"add a {kind.title()} recipient; repeat for more",
        )
    parser.add_argument(
        "--html",
        action="store_true",
        help="the body is HTML (assumed for .html and .htm files)",
    )
    parser.add_argument(
        "--attach",
        action="append",
        default=[],
        type=Path,
        metavar="FILE",
        help="attach a file; repeat for more",
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="show what would be drafted without creating it",
    )
    return run(parser, argv, draft)


def mail_reply(argv: list[str] | None = None) -> int:
    """Save a reply to a message in Drafts. Never sends it."""
    parser = make_parser(
        "Create a reply draft in Apple Mail. Mail sets the recipients, subject"
        " and threading headers; the text goes above the signature and a quote"
        " of the original. The draft is saved in Drafts and is never sent."
    )
    add_account_argument(parser)
    parser.add_argument("id", metavar="ID", help="row ID or RFC Message-ID")
    parser.add_argument(
        "body",
        nargs="?",
        default="-",
        metavar="FILE",
        help="file holding the reply text (default: stdin)",
    )
    parser.add_argument("--all", action="store_true", help="reply to all recipients")
    parser.add_argument(
        "--no-quote", action="store_true", help="leave out the original message"
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="show what would be drafted without creating it",
    )
    return run(parser, argv, reply)


def mail_help(argv: list[str] | None = None) -> int:
    """Print another tool's --help without running the tool."""
    tools = help_targets()
    names = sorted(name.removeprefix("mail-") for name in tools)
    parser = make_parser(
        "Print the --help text of one apple-mail-tools command. It only ever"
        " asks for help, so it can be allowed where the write tools are not."
    )
    parser.add_argument(
        "tool",
        type=lambda text: text.removeprefix("mail-"),
        choices=names,
        metavar="TOOL",
        help=f"command, with or without mail-: {', '.join(names)}",
    )
    args = parser.parse_args(argv)
    name = f"mail-{args.tool}"
    return show_help(name, tools[name], parser.prog)


# Commands


def list_folders(store: MailStore, args: Namespace) -> int:
    rows = (box.as_dict() for box in store.mailboxes(find_account(store, args.account)))
    write_rows(rows, FOLDER_COLUMNS, args.json)
    return 0


def list_messages(store: MailStore, args: Namespace) -> int:
    account = find_account(store, args.account)
    scope = account if args.all_mailboxes else store.mailbox(account, args.mailbox)
    since, until = args.since, args.until
    messages = store.messages(
        scope,
        recursive=args.recursive,
        since=datetime.combine(since, time()) if is_day(since) else since,
        until=datetime.combine(until + timedelta(days=1), time())
        if is_day(until)
        else until,
        sender=args.sender,
        subject=args.subject,
        unread=args.unread,
        flagged=args.flagged,
        sort=args.sort,
        reverse=args.reverse,
        limit=args.limit or None,
        recipients=args.json,
    )
    write_rows((message.as_dict() for message in messages), MESSAGE_COLUMNS, args.json)
    return 0


def fetch_messages(store: MailStore, args: Namespace) -> int:
    messages, status = resolve_each(store, args)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for message in messages:
        try:
            eml = load_eml(store, message)
            path = args.output_dir / f"{message.id}.eml"
            path.write_bytes(eml)
            print(path)
            if args.attachments:
                parsed = email.message_from_bytes(eml)
                attachments_dir = args.output_dir / str(message.id)
                for saved in save_attachments(parsed, attachments_dir):
                    print(saved)
        except MailError as error:
            complain(args.prog, error)
            status = 1
    return status


def show_messages(store: MailStore, args: Namespace) -> int:
    messages, status = resolve_each(store, args)
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
    shown = 0
    for message in messages:
        try:
            raw = load_raw(store, message)
        except MailError as error:
            complain(args.prog, error)
            status = 1
            continue
        text = render_message(message, raw, trim_quotes=args.trim_quotes)
        if args.output_dir:
            path = args.output_dir / f"{message.id}.md"
            path.write_text(text, encoding="utf-8")
            print(path)
        else:
            sys.stdout.write(("\n" if shown else "") + text)
        shown += 1
    return status


def move(store: MailStore, args: Namespace) -> int:
    dest = store.mailbox(find_account(store, args.account), args.target)
    messages, status = resolve_each(store, args)
    for message in messages:
        if message.mailbox == dest:
            complain(args.prog, f"message {message.id} is already in {dest.path}")
    messages = [message for message in messages if message.mailbox != dest]
    if not messages:
        return status
    write_rows((m.as_dict() for m in messages), MESSAGE_COLUMNS, False, sys.stderr)
    plural = "message" if len(messages) == 1 else "messages"
    summary = f"{len(messages)} {plural} to {dest.path}"
    if args.dry_run:
        print(f"Would move {summary}", file=sys.stderr)
        return status
    if not confirmed(f"Move {summary}?", args):
        print("Nothing moved", file=sys.stderr)
        return 1
    newest_before = store.newest_id()
    failures = move_messages(messages, dest)
    status = report(args.prog, failures) or status
    if args.print_ids:
        moved = [message for message in messages if message.id not in failures]
        new_ids = await_new_ids(store, moved, dest, newest_before)
        for message in moved:
            if message.id in new_ids:
                print(new_ids[message.id])
            else:
                complain(args.prog, f"message {message.id}: new ID not found")
                status = 1
    return status


def flag_command(store: MailStore, args: Namespace) -> int:
    messages, status = resolve_each(store, args)
    only_read_status = args.read is not None and not (args.color or args.clear)
    flag = None if args.clear or only_read_status else args.color or FLAG_COLORS[0]
    if args.dry_run:
        changes = [
            "clear flag" if args.clear else f"flag {flag}" if flag else "",
            "" if args.read is None else "mark read" if args.read else "mark unread",
        ]
        change = ", ".join(filter(None, changes))
        for message in messages:
            print(f"Would {change}: {message.id}\t{message.subject}", file=sys.stderr)
        return status
    failures = flag_messages(messages, flag=flag, clear=args.clear, read=args.read)
    return report(args.prog, failures) or status


def open_messages(store: MailStore, args: Namespace) -> int:
    messages, status = resolve_each(store, args)
    for message in messages:
        try:
            open_message(message)
        except MailError as error:
            complain(args.prog, error)
            status = 1
    return status


def draft(store: MailStore, args: Namespace) -> int:
    account = find_account(store, args.account)
    html = args.html or args.body.lower().endswith((".html", ".htm"))
    body = read_body(args.body)
    if args.dry_run:
        kind = "HTML" if html else "text"
        print(f"Would draft in {account.name}: {args.subject!r}", file=sys.stderr)
        for label in ("to", "cc", "bcc", "attach"):
            for value in getattr(args, label):
                print(f"  {label}: {value}", file=sys.stderr)
        print(f"  body: {len(body)} characters of {kind}", file=sys.stderr)
        return 0
    create_draft(
        account,
        subject=args.subject,
        body=body,
        html=html,
        to=args.to,
        cc=args.cc,
        bcc=args.bcc,
        attachments=args.attach,
    )
    return 0


def reply(store: MailStore, args: Namespace) -> int:
    args.ids = [args.id]
    messages, status = resolve_each(store, args)
    if status:
        return status
    if len(messages) > 1:
        ids = ", ".join(str(message.id) for message in messages)
        raise MailError(
            f"{args.id} is stored {len(messages)} times ({ids}); give one row ID"
        )
    (message,) = messages
    body = read_body(args.body)
    quote = "" if args.no_quote else quote_original(message, load_raw(store, message))
    if args.dry_run:
        action = "reply to all" if args.all else "reply"
        print(f"Would {action}: {message.id}\t{message.subject}", file=sys.stderr)
        print(f"  from: {message.sender}", file=sys.stderr)
        print(f"  body: {len(body)} characters of text", file=sys.stderr)
        quoted = len(quote.splitlines()) - 2 if quote else 0
        print(f"  quote: {quoted} lines", file=sys.stderr)
        return 0
    create_reply(message, body=body, quote=quote, reply_all=args.all)
    return 0


def show_help(name: str, entry: Callable[[list[str]], int], prog: str) -> int:
    """Run entry with --help under its own name; argparse exits before work."""
    saved = sys.argv[0]
    sys.argv[0] = name  # argparse takes the usage line's name from here
    try:
        entry(["--help"])
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 0
    finally:
        sys.argv[0] = saved
    complain(prog, f"{name} did not stop at --help")
    return 1


# Shared plumbing


def help_targets() -> dict[str, Callable[[list[str]], int]]:
    """Every console script except mail-help; must match pyproject.toml."""
    return {
        "mail-folders": mail_folders,
        "mail-ls": mail_ls,
        "mail-fetch": mail_fetch,
        "mail-show": mail_show,
        "mail-mv": mail_mv,
        "mail-flag": mail_flag,
        "mail-open": mail_open,
        "mail-draft": mail_draft,
        "mail-reply": mail_reply,
    }


def make_parser(description: str) -> ArgumentParser:
    parser = ArgumentParser(description=description)
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def add_account_argument(parser: ArgumentParser) -> None:
    parser.add_argument(
        "-a",
        "--account",
        default=os.environ.get(ACCOUNT_ENV),
        help=(
            f"account name or UUID (default: ${ACCOUNT_ENV}, else the only"
            " account on a mail server)"
        ),
    )


def add_ids_argument(parser: ArgumentParser) -> None:
    """Message IDs, plus the one account they must all belong to."""
    add_account_argument(parser)
    parser.add_argument(
        "ids",
        nargs="+",
        metavar="ID",
        help="row ID (column 1 of mail-ls) or RFC Message-ID; '-' reads IDs"
        " from stdin, taking the first column of each line",
    )


def add_write_arguments(parser: ArgumentParser) -> None:
    add_ids_argument(parser)
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="show what would change without changing it",
    )


def add_json_argument(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON lines, with more fields, instead of TSV",
    )


def run(
    parser: ArgumentParser,
    argv: list[str] | None,
    command: Callable[[MailStore, Namespace], int],
) -> int:
    """Parse arguments, open the store, and turn MailError into exit status 1."""
    args = parser.parse_args(argv)
    args.prog = parser.prog
    logging.basicConfig(format=f"{parser.prog}: %(message)s", level=logging.WARNING)
    try:
        with MailStore() as store:
            return command(store, args)
    except MailError as error:
        complain(parser.prog, error)
        return 1
    except BrokenPipeError:
        # The reader (e.g. head) went away; keep the interpreter's exit quiet.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1


def resolve_each(store: MailStore, args: Namespace) -> tuple[list[Message], int]:
    """Look up args.ids one by one; report the unknown ones and carry on.

    Only messages in args.account count, so a stray ID cannot reach into
    another account.
    """
    account = find_account(store, args.account)
    messages: list[Message] = []
    status = 0
    for identifier in expand_ids(args.ids):
        try:
            found = store.resolve([identifier])
            mine = [message for message in found if message.mailbox.account == account]
            if not mine:
                raise MailError(f"No message {identifier} in account {account.name}")
            messages += mine
        except MailError as error:
            complain(args.prog, error)
            status = 1
    return messages, status


def find_account(store: MailStore, name: str | None) -> Account:
    """store.account, saying how to choose when no account was named."""
    try:
        return store.account(name)
    except MailError as error:
        if name is not None:
            raise
        raise MailError(f"{error}; choose with --account or ${ACCOUNT_ENV}") from None


def read_body(source: str) -> str:
    """The text of a file, or of stdin for '-'."""
    try:
        return sys.stdin.read() if source == "-" else Path(source).read_text("utf-8")
    except OSError as error:
        raise MailError(f"Cannot read {source}: {error.strerror}") from error


def confirmed(question: str, args: Namespace) -> bool:
    """Ask on the terminal; without one, insist on an explicit --yes."""
    if args.yes:
        return True
    if "-" in args.ids or not sys.stdin.isatty():
        raise MailError("Cannot ask for confirmation here; pass --yes to proceed")
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def report(prog: str, failures: dict[int, str]) -> int:
    for row_id, problem in failures.items():
        complain(prog, f"message {row_id}: {problem}")
    return 1 if failures else 0


def await_new_ids(
    store: MailStore, moved: list[Message], dest: Mailbox, newest_before: int
) -> dict[int, int]:
    """Map old row ID to new for moved messages, once Mail records them.

    A moved message reappears in `dest` under a new, higher row ID a moment
    after the move. It is recognised by its RFC Message-ID, so messages
    without one cannot be followed.
    """
    new_ids: dict[int, int] = {}
    pending = [message for message in moved if message.message_id]
    deadline = time_module.monotonic() + NEW_ID_TIMEOUT
    while pending:
        for message in list(pending):
            try:
                copies = store.resolve([message.message_id or ""])
            except MailError:
                copies = []
            arrived = [
                copy.id
                for copy in copies
                if copy.mailbox == dest
                and copy.id > newest_before
                and copy.id not in new_ids.values()
            ]
            if arrived:
                new_ids[message.id] = arrived[0]
                pending.remove(message)
        if not pending or time_module.monotonic() > deadline:
            break
        time_module.sleep(0.25)
    return new_ids


def complain(prog: str, error: Exception | str) -> None:
    print(f"{prog}: {error}", file=sys.stderr)


def parse_when(text: str) -> date | datetime:
    """Parse YYYY-MM-DD as a day, anything longer as a local date and time."""
    if len(text) == 10:
        return date.fromisoformat(text)
    return datetime.fromisoformat(text)


def is_day(when: date | datetime | None) -> bool:
    return isinstance(when, date) and not isinstance(when, datetime)


def expand_ids(ids: Iterable[str], stdin: TextIO | None = None) -> list[str]:
    """Replace '-' with IDs read from stdin: column 1, minus any header."""
    expanded: list[str] = []
    for identifier in ids:
        if identifier != "-":
            expanded.append(identifier)
            continue
        for line in stdin or sys.stdin:
            first = line.split("\t")[0].strip()
            if first and first != "id":
                expanded.append(first)
    return expanded


def write_rows(
    rows: Iterable[dict],
    columns: tuple[str, ...],
    as_json: bool,
    file: TextIO | None = None,
) -> None:
    """Print rows as TSV with a header, or as JSON lines with every field."""
    file = file or sys.stdout
    if not as_json:
        print("\t".join(columns), file=file)
    for row in rows:
        if as_json:
            print(json.dumps(row, ensure_ascii=False), file=file)
        else:
            print("\t".join(_cell(row[column]) for column in columns), file=file)


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    return " ".join(str(value).split())
