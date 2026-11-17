"""The AppleScript that the write tools hand to osascript."""

import subprocess
from pathlib import Path

import pytest

from mail_tools import (
    MailError,
    actions,
    create_draft,
    flag_messages,
    move_messages,
    open_message,
)

from .conftest import EWS, FULL_ID, PARTIAL_ID


def test_move_runs_one_script_per_source_mailbox(store, scripts):
    dest = store.mailbox(store.account("Exchange"), "Projects")
    failures = move_messages(store.get([FULL_ID, PARTIAL_ID, 6]), dest)

    assert failures == []
    inbox_script, big_deal_script = scripts
    assert f'set box to mailbox "Inbox" of account id "{EWS}"' in inbox_script
    assert "repeat with rowRef in {5, 6}" in inbox_script
    assert f'move m to mailbox "Projects" of account id "{EWS}"' in inbox_script
    assert 'set box to mailbox "Projects/Big Deal" of account' in big_deal_script
    assert "repeat with rowRef in {347852}" in big_deal_script


def test_move_refuses_to_cross_accounts(store, scripts):
    dest = store.mailbox(store.account("Exchange"), "Projects")
    with pytest.raises(MailError, match="Message 9 is in account Google"):
        move_messages(store.get([6, 9]), dest)
    assert scripts == []


def test_flag_statements(store, scripts):
    messages = store.get([6])
    flag_messages(messages, flag="blue", read=True)
    flag_messages(messages, clear=True)
    flag_messages(messages, read=False)

    assert "set flag index of m to 4" in scripts[0]
    assert "set read status of m to true" in scripts[0]
    assert "set flag index of m to -1" in scripts[1]
    assert "flag index" not in scripts[2]
    assert "set read status of m to false" in scripts[2]


def test_nothing_to_do_runs_no_script(store, scripts):
    assert flag_messages(store.get([6])) == []
    assert scripts == []


def test_failures_are_reported_per_message(store, monkeypatch):
    monkeypatch.setattr(
        actions, "_run_osascript", lambda script: "6: Can't get message.\n"
    )
    assert flag_messages(store.get([6, 7]), flag="red") == [
        "message 6: Can't get message."
    ]


def test_create_draft_script(store, scripts, tmp_path):
    attachment = tmp_path / "numbers.tsv"
    attachment.write_text("1\t2\n")
    create_draft(
        store.account("Exchange"),
        subject='Status "today"\nline two',
        body="<p>café</p>",
        html=True,
        to=["a@example.org", "b@example.org"],
        cc=["c@example.org"],
        attachments=[attachment],
    )
    (script,) = scripts
    assert f'set acct to account id "{EWS}"' in script
    assert 'properties {subject:"Status \\"today\\" line two", visible:true}' in script
    assert "set html content to bodyText" in script
    assert 'to recipients with properties {address:"b@example.org"}' in script
    assert 'cc recipients with properties {address:"c@example.org"}' in script
    assert f'file name:(POSIX file "{attachment.resolve()}")' in script
    assert (
        'is "Status \\"today\\" line two" then\n        close window 1 saving yes'
        in (script)
    )
    assert "send" not in script.replace("sender", "")


def test_create_draft_passes_the_body_through_a_file(store, monkeypatch):
    bodies = []

    def fake_run(script):
        path = script.split('read POSIX file "')[1].split('"')[0]
        bodies.append(Path(path).read_text(encoding="utf-8"))
        return ""

    monkeypatch.setattr(actions, "_run_osascript", fake_run)
    create_draft(store.account("Exchange"), body='Plain "text" — ünïcode\n')
    assert bodies == ['Plain "text" — ünïcode\n']


def test_create_draft_checks_attachments_exist(store, scripts, tmp_path):
    with pytest.raises(MailError, match="No such attachment"):
        create_draft(store.account("Exchange"), attachments=[tmp_path / "missing"])
    assert scripts == []


def test_mailbox_names_are_quoted():
    assert actions._quoted('a "b" \\ c') == '"a \\"b\\" \\\\ c"'


def test_osascript_error_becomes_mail_error(monkeypatch):
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "", "Not authorized (-1743)\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(MailError, match=r"AppleScript failed: Not authorized"):
        actions._run_osascript("tell application")


def test_open_message_uses_message_url(store, monkeypatch):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    open_message(store.get([6])[0])
    assert commands == [["open", "message://%3Clunch%40example.org%3E"]]


def test_open_message_needs_a_message_id(store):
    with pytest.raises(MailError, match="Message 7 has no Message-ID"):
        open_message(store.get([7])[0])
