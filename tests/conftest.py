"""Shared fixtures: a small fake Apple Mail store built in tmp_path."""

import functools
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from apple_mail_tools import MailStore, actions, cli, config

EWS = "11111111-AAAA-BBBB-CCCC-000000000001"
GMAIL = "22222222-AAAA-BBBB-CCCC-000000000002"
GOOGLE_PARENT = "33333333-AAAA-BBBB-CCCC-000000000003"
LOCAL = "44444444-AAAA-BBBB-CCCC-000000000004"

FULL_ID = 5
PARTIAL_ID = 347852
ATTACHMENT_BYTES = b"col1\tcol2\n1\t2\n"

# ROWID, url, total_count, unread_count, source
MAILBOXES = [
    (1, f"ews://{EWS}/Inbox", 3, 1, None),
    (2, f"ews://{EWS}/Projects", 0, 0, None),
    (3, f"ews://{EWS}/Projects/Big%20Deal", 1, 0, None),
    (4, f"imap://{GMAIL}/%5BGmail%5D/All%20Mail", 2, 0, None),
    (5, f"imap://{GMAIL}/INBOX", 1, 0, 4),
]

# ROWID, address, comment
ADDRESSES = [
    (1, "rt@example.org", "Ada via RT"),
    (2, "bob@example.org", "Bob Stone"),
    (3, "noreply@example.org", ""),
    (4, "team@example.org", ""),
    (5, "list@example.org", ""),
]

# message, address, type (0 To, 1 Cc), position
RECIPIENTS = [
    (6, 4, 0, 0),
    (6, 2, 0, 1),
    (6, 4, 0, 2),  # Mail sometimes repeats an address
    (6, 5, 1, 3),
    (FULL_ID, 4, 0, 0),
]

# ROWID, sender, subject_prefix, subject, received (in 2026), mailbox, read,
# flagged, flag index, size, Message-ID (as <NAME@example.org>)
MESSAGES = [
    (FULL_ID, 1, "", "Transfer request", "11-02T09:00", 1, 1, 0, None, 900, "full"),
    (6, 2, "Re: ", "Lunch", "11-03T12:30", 1, 0, 1, 4, 300, "lunch"),
    (7, 3, None, "Weekly digest", "11-04T07:00", 1, 1, 1, 0, 5000, None),
    (PARTIAL_ID, 2, None, "Big numbers", "11-05T15:45", 3, 1, 0, None, 2500, "partial"),
    (9, 2, "", "Personal note", "11-06T08:00", 4, 1, 0, None, 100, "note"),
    (10, 3, "", "Receipt", "11-07T08:00", 4, 1, 0, None, 200, "receipt"),
]

# messages.flags as Mail stored it for a test message, by AppleScript flag
# index (None: not flagged). Real values, so the bit offset is not circular.
OBSERVED_FLAGS = {None: 0x20003FC81, 0: 0x20003FC91, 4: 0x2020003FC91}

FULL_EML = b"""\
From: Ada via RT <rt@example.org>
To: team@example.org
Subject: Transfer request
Message-ID: <full@example.org>
Content-Type: text/plain; charset=utf-8

Please transfer the data.
"""

PARTIAL_EML = b"""\
From: Bob Stone <bob@example.org>
Subject: Big numbers
Message-ID: <partial@example.org>
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="XX"

--XX
Content-Type: text/plain; charset=utf-8

Numbers attached.

--XX
Content-Type: text/tab-separated-values; name="numbers.tsv"
Content-Disposition: attachment; filename="numbers.tsv"
Content-Transfer-Encoding: base64
X-Apple-Content-Length: 22


--XX--
"""


def pytest_addoption(parser):
    parser.addoption(
        "--run-integration",
        action="store_true",
        default=False,
        help="run tests that read the real Apple Mail store",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-integration"):
        return
    skip = pytest.mark.skip(reason="need --run-integration to run")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def config_file(monkeypatch, tmp_path) -> Path:
    """Where the tools look for config.toml: in tmp_path, absent until written.

    Keeps the user's own config out of every test.
    """
    path = tmp_path / "config.toml"
    monkeypatch.setattr(config, "default_path", lambda: path)
    return path


@pytest.fixture
def hide_lunch(config_file):
    """Hide message 6, "Re: Lunch", matching across its prefix and case."""
    config_file.write_text('hide_subjects = ["RE: LUN"]\n')


@pytest.fixture
def cli_store(monkeypatch, mail_dir, accounts_db):
    """Point the console scripts at the fake store, with Exchange chosen."""
    monkeypatch.setattr(
        cli, "MailStore", functools.partial(MailStore, mail_dir, accounts_db)
    )
    monkeypatch.setenv(cli.ACCOUNT_ENV, "Exchange")


@pytest.fixture
def scripts(monkeypatch):
    """Capture AppleScript instead of running it; each reports no failures."""
    captured = []

    def fake_run(script):
        captured.append(script)
        return ""

    monkeypatch.setattr(actions, "_run_osascript", fake_run)
    return captured


@pytest.fixture
def store(mail_dir, accounts_db):
    with MailStore(mail_dir, accounts_db) as mail_store:
        yield mail_store


@pytest.fixture
def mail_dir(tmp_path) -> Path:
    """A ~/Library/Mail look-alike holding MAILBOXES and MESSAGES."""
    mail = tmp_path / "Mail"
    root = mail / "V10"
    (root / "MailData").mkdir(parents=True)
    _build_envelope_index(root / "MailData" / "Envelope Index")

    inbox = root / EWS / "Inbox.mbox" / "STORE-UUID" / "Data"
    _write_emlx(inbox / "Messages" / f"{FULL_ID}.emlx", FULL_EML)

    big_deal = root / EWS / "Projects.mbox" / "Big Deal.mbox" / "STORE-UUID" / "Data"
    shard = big_deal / "7" / "4" / "3"
    _write_emlx(shard / "Messages" / f"{PARTIAL_ID}.partial.emlx", PARTIAL_EML)
    attachment = shard / "Attachments" / str(PARTIAL_ID) / "2" / "numbers.tsv"
    attachment.parent.mkdir(parents=True)
    attachment.write_bytes(ATTACHMENT_BYTES)
    return mail


@pytest.fixture
def accounts_db(tmp_path) -> Path:
    """An Accounts4.sqlite look-alike naming the two accounts."""
    path = tmp_path / "Accounts4.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE ZACCOUNT (Z_PK INTEGER PRIMARY KEY, ZIDENTIFIER TEXT,"
        " ZACCOUNTDESCRIPTION TEXT, ZPARENTACCOUNT INTEGER)"
    )
    db.executemany(
        "INSERT INTO ZACCOUNT VALUES (?, ?, ?, ?)",
        [
            (1, EWS, "Exchange", None),
            (2, GOOGLE_PARENT, "Google", None),
            (3, GMAIL, None, 2),
        ],
    )
    db.commit()
    db.close()
    return path


def _build_envelope_index(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE mailboxes (ROWID INTEGER PRIMARY KEY, url TEXT,
            total_count INTEGER, unread_count INTEGER, source INTEGER);
        CREATE TABLE addresses (ROWID INTEGER PRIMARY KEY, address TEXT,
            comment TEXT);
        CREATE TABLE subjects (ROWID INTEGER PRIMARY KEY, subject TEXT);
        CREATE TABLE message_global_data (ROWID INTEGER PRIMARY KEY,
            message_id_header TEXT);
        CREATE TABLE messages (ROWID INTEGER PRIMARY KEY,
            global_message_id INTEGER, sender INTEGER, subject_prefix TEXT,
            subject INTEGER, date_sent INTEGER, date_received INTEGER,
            mailbox INTEGER, read INTEGER, flagged INTEGER, deleted INTEGER,
            size INTEGER, flags INTEGER);
        CREATE TABLE recipients (ROWID INTEGER PRIMARY KEY,
            message INTEGER NOT NULL, address INTEGER NOT NULL,
            type INTEGER, position INTEGER);
        """
    )
    db.executemany("INSERT INTO mailboxes VALUES (?, ?, ?, ?, ?)", MAILBOXES)
    db.executemany("INSERT INTO addresses VALUES (?, ?, ?)", ADDRESSES)
    db.executemany(
        "INSERT INTO recipients (message, address, type, position) VALUES (?, ?, ?, ?)",
        RECIPIENTS,
    )
    for row in MESSAGES:
        row_id, sender, prefix, subject, received, mailbox = row[:6]
        read, flagged, flag_color, size, name = row[6:]
        timestamp = int(datetime.fromisoformat(f"2026-{received}").timestamp())
        header = f"<{name}@example.org>" if name else None
        db.execute("INSERT INTO subjects VALUES (?, ?)", (row_id, subject))
        db.execute("INSERT INTO message_global_data VALUES (?, ?)", (row_id, header))
        db.execute(
            "INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (
                row_id,
                row_id,
                sender,
                prefix,
                row_id,
                timestamp - 60,
                timestamp,
                mailbox,
                read,
                flagged,
                size,
                OBSERVED_FLAGS[flag_color],
            ),
        )
    db.commit()
    db.close()


def _write_emlx(path: Path, eml: bytes) -> None:
    path.parent.mkdir(parents=True)
    plist = b'<?xml version="1.0" encoding="UTF-8"?>\n<plist><dict/></plist>\n'
    path.write_bytes(b"%d\n" % len(eml) + eml + plist)
