"""Console scripts: mail-folders, mail-ls, mail-fetch."""

from __future__ import annotations

import email
import json
import logging
import os
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import TextIO

from . import __version__
from .emlx import load_eml, save_attachments
from .store import SORTS, MailError, MailStore

ACCOUNT_ENV = "MAIL_TOOLS_ACCOUNT"
DEFAULT_ACCOUNT = "Exchange"
DEFAULT_MAILBOX = "Inbox"

FOLDER_COLUMNS = ("account", "mailbox", "total", "unread")
MESSAGE_COLUMNS = ("id", "date", "read", "flag", "from", "subject", "mailbox")


# Entry points


def mail_folders(argv: list[str] | None = None) -> int:
    """List mailboxes with their full nested paths and message counts."""
    parser = make_parser("List Apple Mail mailboxes with message counts.")
    parser.add_argument(
        "-a", "--account", help="account name or UUID (default: every account)"
    )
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
    parser.add_argument(
        "ids",
        nargs="+",
        metavar="ID",
        help="row ID (column 1 of mail-ls) or RFC Message-ID; '-' reads IDs"
        " from stdin, taking the first column of each line",
    )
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


# Commands


def list_folders(store: MailStore, args: Namespace) -> int:
    account = store.account(args.account) if args.account else None
    rows = (box.as_dict() for box in store.mailboxes(account))
    write_rows(rows, FOLDER_COLUMNS, args.json)
    return 0


def list_messages(store: MailStore, args: Namespace) -> int:
    account = store.account(args.account)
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
    )
    write_rows((message.as_dict() for message in messages), MESSAGE_COLUMNS, args.json)
    return 0


def fetch_messages(store: MailStore, args: Namespace) -> int:
    status = 0
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for identifier in expand_ids(args.ids):
        try:
            for message in store.resolve([identifier]):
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


# Shared plumbing


def make_parser(description: str) -> ArgumentParser:
    parser = ArgumentParser(description=description)
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def add_account_argument(parser: ArgumentParser) -> None:
    parser.add_argument(
        "-a",
        "--account",
        default=os.environ.get(ACCOUNT_ENV, DEFAULT_ACCOUNT),
        help=f"account name or UUID (default: ${ACCOUNT_ENV}, else %(default)s)",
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


def complain(prog: str, error: Exception) -> None:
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
