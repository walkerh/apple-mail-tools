"""Checks against the real Apple Mail store. Run with --run-integration.

These read whatever mail is on this machine, so they assert on structure
only: the schema, the on-disk layout and the .emlx format.
"""

import email
import os

import pytest

from apple_mail_tools import MailError, MailStore, load_eml
from apple_mail_tools.cli import ACCOUNT_ENV, DEFAULT_ACCOUNT, DEFAULT_MAILBOX

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def store():
    with MailStore() as mail_store:
        yield mail_store


@pytest.fixture(scope="module")
def recent(store):
    """The newest messages in the default account's Inbox."""
    account = store.account(os.environ.get(ACCOUNT_ENV, DEFAULT_ACCOUNT))
    return store.messages(store.mailbox(account, DEFAULT_MAILBOX), limit=40)


def test_recent_messages_load_as_eml(store, recent):
    loaded = 0
    for message in recent:
        try:
            parsed = email.message_from_bytes(load_eml(store, message))
        except MailError:
            continue  # not downloaded
        loaded += 1
        assert parsed["From"] or parsed["Subject"] or parsed["Date"]
        assert not [part for part in parsed.walk() if "X-Apple-Content-Length" in part]
    assert loaded


def test_recent_messages_resolve_by_message_id(store, recent):
    with_header = [message for message in recent if message.message_id]
    assert with_header
    for message in with_header[:5]:
        assert message.id in [found.id for found in store.resolve([message.message_id])]


def test_accounts_have_names_and_mailboxes(store):
    accounts = store.accounts()
    assert accounts
    assert any(account.name != account.uuid for account in accounts)
    assert all(store.mailboxes(account) for account in accounts)
