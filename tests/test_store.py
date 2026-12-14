"""MailStore queries against the fake Envelope Index."""

import sqlite3
from datetime import datetime

import pytest

from apple_mail_tools import MailError, MailStore
from apple_mail_tools import store as store_module

from .conftest import EWS, FULL_ID, GMAIL, LOCAL, PARTIAL_ID


def ids(messages):
    return [message.id for message in messages]


def test_accounts_are_named_from_accounts_db(store):
    assert [(a.name, a.uuid, a.scheme) for a in store.accounts()] == [
        ("Exchange", EWS, "ews"),
        ("Google", GMAIL, "imap"),
    ]


def test_accounts_fall_back_to_uuid(mail_dir, tmp_path):
    with MailStore(mail_dir, tmp_path / "missing.sqlite") as store:
        assert [a.name for a in store.accounts()] == [EWS, GMAIL]


def test_account_lookup(store):
    assert store.account("exchange").uuid == EWS
    assert store.account(GMAIL.lower()).name == "Google"
    with pytest.raises(MailError, match="No account named 'Yahoo'"):
        store.account("Yahoo")


def test_account_without_name_is_the_only_server_account(mail_dir, accounts_db):
    index = mail_dir / "V10" / "MailData" / "Envelope Index"
    with sqlite3.connect(index) as db:
        db.execute("DELETE FROM mailboxes WHERE url LIKE 'imap:%'")
        db.execute(
            "INSERT INTO mailboxes VALUES (9, ?, 0, 0, NULL)",
            (f"local://{LOCAL}/Notes",),
        )
    with MailStore(mail_dir, accounts_db) as store:
        assert store.account().uuid == EWS


def test_account_without_name_refuses_to_guess(store):
    with pytest.raises(MailError, match="No account given and 2 server accounts"):
        store.account()


def test_mailboxes_have_decoded_nested_paths(store):
    exchange = store.account("Exchange")
    assert [box.path for box in store.mailboxes(exchange)] == [
        "Inbox",
        "Projects",
        "Projects/Big Deal",
    ]
    assert len(store.mailboxes()) == 5


def test_mailbox_lookup_ignores_case(store):
    exchange = store.account("Exchange")
    assert store.mailbox(exchange, "projects/big deal").id == 3
    with pytest.raises(MailError, match="No mailbox 'Nope'"):
        store.mailbox(exchange, "Nope")


def test_messages_newest_first(store):
    inbox = store.mailbox(store.account("Exchange"), "Inbox")
    messages = store.messages(inbox)
    assert ids(messages) == [7, 6, FULL_ID]
    assert ids(store.messages(inbox, reverse=True, limit=2)) == [FULL_ID, 6]


def test_message_fields(store):
    lunch = store.get([6])[0]
    assert lunch.subject == "Re: Lunch"
    assert lunch.sender == "Bob Stone <bob@example.org>"
    assert lunch.message_id == "<lunch@example.org>"
    assert lunch.date.replace(tzinfo=None) == datetime(2026, 11, 3, 12, 30)
    assert lunch.date.tzinfo is not None
    assert (lunch.read, lunch.flag) == (False, "blue")
    assert lunch.mailbox.path == "Inbox"


def test_messages_with_recipients(store, monkeypatch):
    monkeypatch.setattr(store_module, "RECIPIENT_BATCH", 2)
    inbox = store.mailbox(store.account("Exchange"), "Inbox")
    plain = store.messages(inbox)
    assert [(m.to, m.cc) for m in plain] == [(None, None)] * 3
    found = store.messages(inbox, recipients=True)
    assert ids(found) == [7, 6, FULL_ID]
    assert [(m.to, m.cc) for m in found] == [
        ((), ()),
        (("team@example.org", "bob@example.org"), ("list@example.org",)),
        (("team@example.org",), ()),
    ]


def test_flag_colour(store):
    by_id = {message.id: message.flag for message in store.get([FULL_ID, 6, 7])}
    assert by_id == {FULL_ID: None, 6: "blue", 7: "red"}


def test_messages_filters(store):
    inbox = store.mailbox(store.account("Exchange"), "Inbox")
    assert ids(store.messages(inbox, unread=True)) == [6]
    assert ids(store.messages(inbox, flagged=True)) == [7, 6]
    assert ids(store.messages(inbox, sender="STONE")) == [6]
    assert ids(store.messages(inbox, sender="rt@")) == [FULL_ID]
    assert ids(store.messages(inbox, subject="re: lunch")) == [6]
    # Most messages have a NULL prefix, as "Weekly digest" does.
    assert ids(store.messages(inbox, subject="digest")) == [7]
    assert ids(store.messages(inbox, sort="size")) == [7, FULL_ID, 6]
    # Subjects sort without their "Re: " prefix.
    assert ids(store.messages(inbox, sort="subject")) == [6, FULL_ID, 7]


def test_messages_date_range(store):
    inbox = store.mailbox(store.account("Exchange"), "Inbox")
    since = datetime(2026, 11, 3, 12, 30)
    assert ids(store.messages(inbox, since=since)) == [7, 6]
    assert ids(store.messages(inbox, until=since)) == [FULL_ID]


def test_messages_recursive_and_whole_account(store):
    exchange = store.account("Exchange")
    projects = store.mailbox(exchange, "Projects")
    assert ids(store.messages(projects)) == []
    assert ids(store.messages(projects, recursive=True)) == [PARTIAL_ID]
    assert ids(store.messages(exchange)) == [PARTIAL_ID, 7, 6, FULL_ID]


def test_label_mailboxes_are_unsupported(store):
    google = store.account("Google")
    with pytest.raises(MailError, match="'INBOX' is a label mailbox"):
        store.messages(store.mailbox(google, "INBOX"))


def test_unknown_sort_key(store):
    with pytest.raises(MailError, match="Unknown sort key"):
        store.messages(store.account("Exchange"), sort="colour")


def test_resolve_accepts_row_ids_and_message_ids(store):
    found = store.resolve(["<partial@example.org>", "6", "full@example.org"])
    assert ids(found) == [PARTIAL_ID, 6, FULL_ID]


def test_resolve_reports_missing(store):
    with pytest.raises(MailError, match="No message with ID 999"):
        store.resolve(["999"])
    with pytest.raises(MailError, match="No message with Message-ID <x@y>"):
        store.resolve(["<x@y>"])


def test_missing_mail_dir(tmp_path):
    with pytest.raises(MailError, match="Cannot read"):
        MailStore(tmp_path / "nowhere")


# Hidden messages (hide_subjects in config.toml)


@pytest.fixture
def hidden_store(hide_lunch, mail_dir, accounts_db):
    with MailStore(mail_dir, accounts_db) as mail_store:
        yield mail_store


def test_hidden_messages_are_not_listed_and_limits_still_fill(hidden_store):
    exchange = hidden_store.account("Exchange")
    assert ids(hidden_store.messages(exchange, limit=3)) == [PARTIAL_ID, 7, FULL_ID]
    assert hidden_store.messages(exchange, subject="lunch") == []


def test_hidden_messages_cannot_be_resolved(hidden_store):
    with pytest.raises(MailError, match="No message with ID 6, or it is hidden"):
        hidden_store.resolve(["6"])
    with pytest.raises(MailError) as caught:
        hidden_store.resolve(["<lunch@example.org>"])
    # The error names what was asked for, never the hidden row ID.
    assert str(caught.value) == (
        "No message with Message-ID <lunch@example.org>, or it is hidden"
    )
    assert ids(hidden_store.resolve(["5"])) == [FULL_ID]


def test_not_found_mentions_hiding_only_when_configured(store):
    with pytest.raises(MailError) as caught:
        store.resolve(["999"])
    assert "hidden" not in str(caught.value)
