"""Read-only access to Apple Mail's message index.

Mail keeps one SQLite database, the Envelope Index, describing every message
in every account. This module queries it directly and never writes to it.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

# Mail's flag colours by index: AppleScript's `flag index`, stored in bits
# 39-41 of messages.flags. (The flag_color column does not track it.)
FLAG_COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "gray")

# Sort key -> (SQL expression, natural direction).
SORTS = {
    "date": ("m.date_received", "DESC"),
    "from": ("a.address COLLATE NOCASE", "ASC"),
    "subject": ("s.subject COLLATE NOCASE", "ASC"),
    "size": ("m.size", "DESC"),
}

# recipients.type values, checked against messages' To and Cc headers.
RECIPIENT_TO = 0
RECIPIENT_CC = 1
RECIPIENT_BATCH = 10_000  # message IDs per recipients query

# A message's whole subject; subject_prefix is NULL, not empty, for most.
FULL_SUBJECT = "coalesce(m.subject_prefix, '') || s.subject"

MESSAGE_SELECT = """
    SELECT m.ROWID, g.message_id_header, m.date_received, m.date_sent, m.read,
           m.flagged, (m.flags >> 39) & 7, m.size, a.comment, a.address,
           m.subject_prefix, s.subject, m.mailbox
    FROM messages m
    JOIN subjects s ON s.ROWID = m.subject
    LEFT JOIN addresses a ON a.ROWID = m.sender
    LEFT JOIN message_global_data g ON g.ROWID = m.global_message_id
"""


class MailError(Exception):
    """A problem the user can act on: bad name, missing message, no access."""


class MailStore:
    """Apple Mail's on-disk store, opened read-only."""

    def __init__(self, mail_dir: Path | None = None, accounts_db: Path | None = None):
        # Imported here: config needs MailError from this module.
        from .config import load_config

        library = Path.home() / "Library"
        self.hide_subjects = load_config().hide_subjects
        self.root = _version_dir(mail_dir or library / "Mail")
        self._accounts_db = accounts_db or library / "Accounts" / "Accounts4.sqlite"
        self._db = _connect(self.root / "MailData" / "Envelope Index")
        self._mailboxes: dict[int, Mailbox] | None = None

    def __enter__(self) -> MailStore:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        self._db.close()

    def accounts(self) -> list[Account]:
        found = {box.account.uuid: box.account for box in self._boxes().values()}
        return sorted(found.values(), key=lambda account: account.name.lower())

    def account(self, name: str | None = None) -> Account:
        """Find an account by its name in Mail or by its UUID.

        With no name, the only account on a mail server, ignoring the
        mailboxes kept on this Mac ("On My Mac", scheme local).
        """
        accounts = self.accounts()
        if name is None:
            matches = [a for a in accounts if a.scheme != "local"]
            if len(matches) == 1:
                return matches[0]
            problem = f"No account given and {len(matches)} server accounts"
        else:
            wanted = name.lower()
            matches = [
                a for a in accounts if wanted in (a.name.lower(), a.uuid.lower())
            ]
            if len(matches) == 1:
                return matches[0]
            problem = "More than one account matches" if matches else "No account named"
            problem = f"{problem} {name!r}"
        known = ", ".join(f"{a.name} ({a.uuid})" for a in accounts)
        raise MailError(f"{problem}; accounts: {known}")

    def mailboxes(self, account: Account | None = None) -> list[Mailbox]:
        boxes = [
            box
            for box in self._boxes().values()
            if account is None or box.account == account
        ]
        return sorted(boxes, key=lambda b: (b.account.name.lower(), b.path.lower()))

    def mailbox(self, account: Account, path: str) -> Mailbox:
        """Find a mailbox by full path; case is ignored if that is unambiguous."""
        wanted = path.strip("/")
        boxes = self.mailboxes(account)
        exact = [box for box in boxes if box.path == wanted]
        folded = [box for box in boxes if box.path.lower() == wanted.lower()]
        for matches in (exact, folded):
            if len(matches) == 1:
                return matches[0]
        problem = "More than one mailbox matches" if folded else "No mailbox"
        raise MailError(f"{problem} {path!r} in account {account.name}")

    def messages(
        self,
        scope: Account | Mailbox,
        *,
        recursive: bool = False,
        since: datetime | None = None,
        until: datetime | None = None,
        sender: str | None = None,
        subject: str | None = None,
        unread: bool = False,
        flagged: bool = False,
        sort: str = "date",
        reverse: bool = False,
        limit: int | None = 20,
        recipients: bool = False,
    ) -> list[Message]:
        """List messages in a mailbox, or in a whole account.

        `since` is inclusive and `until` exclusive. `sender` and `subject` are
        case-insensitive substrings. Each sort key has a natural direction
        (newest first for "date"); `reverse` flips it. With `recipients`, each
        message carries its To and Cc addresses.
        """
        visible, hidden_params = self._visible_clause()
        where = ["m.deleted = 0", self._scope_clause(scope, recursive), visible]
        params: list[str | int] = [*hidden_params]
        if since is not None:
            where.append("m.date_received >= ?")
            params.append(int(since.timestamp()))
        if until is not None:
            where.append("m.date_received < ?")
            params.append(int(until.timestamp()))
        if sender:
            where.append("instr(lower(a.comment || ' ' || a.address), lower(?))")
            params.append(sender)
        if subject:
            where.append(f"instr(lower({FULL_SUBJECT}), lower(?))")
            params.append(subject)
        if unread:
            where.append("m.read = 0")
        if flagged:
            where.append("m.flagged = 1")
        sql = f"{MESSAGE_SELECT} WHERE {' AND '.join(where)} {_order_by(sort, reverse)}"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        found = [self._message(row) for row in self._db.execute(sql, params)]
        return self._with_recipients(found) if recipients else found

    def resolve(self, identifiers: Iterable[str]) -> list[Message]:
        """Look up messages by row ID or RFC Message-ID, in the order given.

        A Message-ID stored in several mailboxes yields every copy.
        """
        row_ids: list[int] = []
        for identifier in identifiers:
            if identifier.isdigit():
                row_ids.append(int(identifier))
            else:
                row_ids += self._row_ids_for_header(identifier)
        return self.get(row_ids)

    def get(self, row_ids: Iterable[int]) -> list[Message]:
        """Look up messages by row ID, in the order given."""
        row_ids = list(row_ids)
        visible, params = self._visible_clause()
        sql = f"{MESSAGE_SELECT} WHERE m.ROWID IN ({_csv(row_ids)}) AND {visible}"
        found = {row[0]: self._message(row) for row in self._db.execute(sql, params)}
        missing = [row_id for row_id in row_ids if row_id not in found]
        if missing:
            raise MailError(f"No message with ID {_csv(missing)}{self._or_hidden()}")
        return [found[row_id] for row_id in row_ids]

    def newest_id(self) -> int:
        """The highest row ID in use; any message added later gets a higher one."""
        return self._db.execute("SELECT max(ROWID) FROM messages").fetchone()[0] or 0

    # Helpers

    def _visible_clause(self) -> tuple[str, list[str]]:
        """SQL condition leaving out hidden messages, and its parameters.

        Needs `m` (messages) and `s` (subjects) in the query. A hidden
        message is treated everywhere as if it were not there.
        """
        if not self.hide_subjects:
            return "1", []
        tests = " OR ".join(
            [f"instr(lower({FULL_SUBJECT}), lower(?))"] * len(self.hide_subjects)
        )
        return f"NOT ({tests})", list(self.hide_subjects)

    def _or_hidden(self) -> str:
        """Added to "not found" errors, which a hidden message also gets."""
        return ", or it is hidden" if self.hide_subjects else ""

    def _scope_clause(self, scope: Account | Mailbox, recursive: bool) -> str:
        """SQL condition selecting the messages in an account or mailbox.

        Label mailboxes (those with a `source`, as Gmail uses) hold no messages
        of their own and are not supported.
        """
        if isinstance(scope, Account):
            boxes = self.mailboxes(scope)
        elif scope.source is not None:
            raise MailError(f"{scope.path!r} is a label mailbox, which is unsupported")
        elif recursive:
            prefix = scope.path + "/"
            boxes = [
                box
                for box in self.mailboxes(scope.account)
                if box == scope or box.path.startswith(prefix)
            ]
        else:
            boxes = [scope]
        stored = [box.id for box in boxes if box.source is None]
        return f"m.mailbox IN ({_csv(stored)})"

    def _with_recipients(self, messages: list[Message]) -> list[Message]:
        """Copies of `messages` carrying their To and Cc addresses, in order."""
        found: dict[int, dict[int, list[str]]] = {}
        for start in range(0, len(messages), RECIPIENT_BATCH):
            batch = [m.id for m in messages[start : start + RECIPIENT_BATCH]]
            for message, kind, address in self._db.execute(
                "SELECT r.message, r.type, a.address FROM recipients r"
                " JOIN addresses a ON a.ROWID = r.address"
                f" WHERE r.message IN ({_csv(batch)}) ORDER BY r.message, r.position"
            ):
                # Mail sometimes indexes an address more than once per header.
                seen = found.setdefault(message, {}).setdefault(kind, [])
                if address not in seen:
                    seen.append(address)
        return [
            replace(
                m,
                to=tuple(found.get(m.id, {}).get(RECIPIENT_TO, ())),
                cc=tuple(found.get(m.id, {}).get(RECIPIENT_CC, ())),
            )
            for m in messages
        ]

    def _row_ids_for_header(self, message_id: str) -> list[int]:
        # Hidden copies are left out here, not by get(), so that the error
        # names the Message-ID given and never a hidden message's row ID.
        bare = message_id.strip().strip("<>")
        visible, params = self._visible_clause()
        rows = self._db.execute(
            "SELECT m.ROWID FROM message_global_data g"
            " JOIN messages m ON m.global_message_id = g.ROWID"
            " JOIN subjects s ON s.ROWID = m.subject"
            f" WHERE g.message_id_header IN (?, ?) AND {visible} ORDER BY m.ROWID",
            [f"<{bare}>", bare, *params],
        ).fetchall()
        if not rows:
            raise MailError(
                f"No message with Message-ID {message_id}{self._or_hidden()}"
            )
        return [row[0] for row in rows]

    def _message(self, row: tuple) -> Message:
        flag_color = row[6] if row[6] in range(len(FLAG_COLORS)) else 0
        return Message(
            id=row[0],
            message_id=row[1],
            date=_local_time(row[2]),
            date_sent=_local_time(row[3]),
            read=bool(row[4]),
            flag=FLAG_COLORS[flag_color] if row[5] else None,
            size=row[7],
            from_name=row[8] or "",
            from_address=row[9] or "",
            subject=(row[10] or "") + row[11],
            mailbox=self._boxes()[row[12]],
        )

    def _boxes(self) -> dict[int, Mailbox]:
        if self._mailboxes is None:
            names = _account_names(self._accounts_db)
            accounts: dict[str, Account] = {}
            self._mailboxes = {}
            for row_id, url, total, unread, source in self._db.execute(
                "SELECT ROWID, url, total_count, unread_count, source FROM mailboxes"
            ):
                scheme, _, rest = url.partition("://")
                uuid, _, path = rest.partition("/")
                account = accounts.setdefault(
                    uuid, Account(uuid, names.get(uuid) or uuid, scheme)
                )
                self._mailboxes[row_id] = Mailbox(
                    row_id, account, unquote(path), total, unread, source
                )
        return self._mailboxes


@dataclass(frozen=True)
class Account:
    uuid: str
    name: str
    scheme: str  # ews, imap or local


@dataclass(frozen=True)
class Mailbox:
    id: int
    account: Account
    path: str  # full nested path, e.g. "Projects/Big Deal"
    total: int
    unread: int
    source: int | None  # set on label mailboxes, which are unsupported

    def as_dict(self) -> dict:
        return {
            "account": self.account.name,
            "mailbox": self.path,
            "total": self.total,
            "unread": self.unread,
            "id": self.id,
            "account_uuid": self.account.uuid,
        }


@dataclass(frozen=True)
class Message:
    id: int  # row ID in the Envelope Index; also the name of the .emlx file
    message_id: str | None  # RFC Message-ID header
    date: datetime | None  # received
    date_sent: datetime | None
    read: bool
    flag: str | None  # flag colour, or None if not flagged
    size: int
    from_name: str
    from_address: str
    subject: str
    mailbox: Mailbox  # where the message is stored
    to: tuple[str, ...] | None = None  # None: not looked up
    cc: tuple[str, ...] | None = None

    @property
    def sender(self) -> str:
        if self.from_name and self.from_address:
            return f"{self.from_name} <{self.from_address}>"
        return self.from_name or self.from_address

    def as_dict(self) -> dict:
        row: dict[str, object] = {
            "id": self.id,
            "date": _iso(self.date),
            "read": self.read,
            "flag": self.flag,
            "from": self.sender,
            "subject": self.subject,
            "mailbox": self.mailbox.path,
            "account": self.mailbox.account.name,
            "from_name": self.from_name,
            "from_address": self.from_address,
            "date_sent": _iso(self.date_sent),
            "size": self.size,
            "message_id": self.message_id,
        }
        if self.to is not None:
            row["to"] = list(self.to)
        if self.cc is not None:
            row["cc"] = list(self.cc)
        return row


def _version_dir(mail_dir: Path) -> Path:
    """Return the newest V<n> directory under ~/Library/Mail."""
    try:
        versions = [p for p in mail_dir.iterdir() if re.fullmatch(r"V\d+", p.name)]
    except OSError as error:
        raise MailError(f"Cannot read {mail_dir}: {error}") from error
    if not versions:
        raise MailError(f"No Mail data found in {mail_dir}")
    return max(versions, key=lambda p: int(p.name[1:]))


def _connect(path: Path) -> sqlite3.Connection:
    try:
        db = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
        db.execute("SELECT count(*) FROM sqlite_master")
    except sqlite3.Error as error:
        raise MailError(
            f"Cannot open {path}: {error}. The terminal needs Full Disk Access."
        ) from error
    return db


def _account_names(accounts_db: Path) -> dict[str, str]:
    """Map account UUID to its name in Mail; empty if the lookup fails.

    IMAP accounts carry no description of their own, so fall back to the
    parent account (e.g. "Google" or "iCloud").
    """
    try:
        db = sqlite3.connect(f"file:{quote(str(accounts_db))}?mode=ro", uri=True)
    except sqlite3.Error:
        return {}
    try:
        return dict(
            db.execute(
                "SELECT a.ZIDENTIFIER,"
                " coalesce(nullif(a.ZACCOUNTDESCRIPTION, ''), p.ZACCOUNTDESCRIPTION)"
                " FROM ZACCOUNT a LEFT JOIN ZACCOUNT p ON p.Z_PK = a.ZPARENTACCOUNT"
            )
        )
    except sqlite3.Error:
        return {}
    finally:
        db.close()


def _order_by(sort: str, reverse: bool) -> str:
    try:
        expression, direction = SORTS[sort]
    except KeyError:
        raise MailError(f"Unknown sort key {sort!r}; use {', '.join(SORTS)}") from None
    if reverse:
        direction = "ASC" if direction == "DESC" else "DESC"
    return f"ORDER BY {expression} {direction}, m.ROWID {direction}"


def _csv(numbers: Iterable[int]) -> str:
    return ", ".join(str(int(number)) for number in numbers)


def _local_time(timestamp: int | None) -> datetime | None:
    """Mail stores Unix seconds; return an aware datetime in local time."""
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp).astimezone()


def _iso(when: datetime | None) -> str | None:
    return when.isoformat(timespec="seconds") if when else None
