"""The console scripts, run against the fake store."""

import io
import json

import pytest

from apple_mail_tools import cli

from .conftest import ATTACHMENT_BYTES, FULL_EML, FULL_ID, PARTIAL_ID

pytestmark = pytest.mark.usefixtures("cli_store")


def test_mail_ls_pipes_into_mail_fetch(tmp_path, capsys, monkeypatch):
    assert cli.mail_ls(["-A"]) == 0
    listing = capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO(listing))

    assert cli.mail_fetch(["-", "-o", str(tmp_path / "out")]) == 1

    captured = capsys.readouterr()
    written = captured.out.splitlines()
    assert written == [
        str(tmp_path / "out" / f"{PARTIAL_ID}.eml"),
        str(tmp_path / "out" / f"{FULL_ID}.eml"),
    ]
    # Messages 6 and 7 have no file on disk.
    assert captured.err.count("has no file") == 2


def test_mail_folders_tsv(capsys):
    assert cli.mail_folders([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "account\tmailbox\ttotal\tunread"
    assert lines[1:] == [
        "Exchange\tInbox\t3\t1",
        "Exchange\tProjects\t0\t0",
        "Exchange\tProjects/Big Deal\t1\t0",
    ]


def test_mail_folders_one_account_json(capsys):
    assert cli.mail_folders(["--account", "google", "--json"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["mailbox"] for row in rows] == ["[Gmail]/All Mail", "INBOX"]


def test_mail_ls_defaults_to_exchange_inbox(capsys):
    assert cli.mail_ls([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "id\tdate\tread\tflag\tfrom\tsubject\tmailbox"
    assert [line.split("\t")[0] for line in lines[1:]] == ["7", "6", "5"]
    assert lines[2].split("\t")[2:] == [
        "0",
        "blue",
        "Bob Stone <bob@example.org>",
        "Re: Lunch",
        "Inbox",
    ]


def test_mail_ls_filters(capsys):
    args = ["--since", "2026-11-03", "--until", "2026-11-03", "--unread", "--json"]
    assert cli.mail_ls(args) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["id"] for row in rows] == [6]
    assert rows[0]["message_id"] == "<lunch@example.org>"


def test_mail_ls_account_from_environment(capsys, monkeypatch):
    monkeypatch.setenv(cli.ACCOUNT_ENV, "Google")
    assert cli.mail_ls(["-A"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("\t")[0] for line in lines[1:]] == ["10", "9"]


def test_mail_ls_unknown_mailbox(capsys):
    assert cli.mail_ls(["-m", "Nope"]) == 1
    assert "No mailbox 'Nope'" in capsys.readouterr().err


def test_mail_fetch_by_message_id(tmp_path, capsys):
    assert cli.mail_fetch(["<full@example.org>", "-o", str(tmp_path)]) == 0
    assert (tmp_path / f"{FULL_ID}.eml").read_bytes() == FULL_EML


def test_mail_fetch_attachments(tmp_path, capsys):
    args = [str(PARTIAL_ID), "-o", str(tmp_path), "--attachments"]
    assert cli.mail_fetch(args) == 0
    saved = tmp_path / str(PARTIAL_ID) / "numbers.tsv"
    assert saved.read_bytes() == ATTACHMENT_BYTES
    assert str(saved) in capsys.readouterr().out.splitlines()


def test_mail_show_prints_messages_separated_by_a_blank_line(capsys):
    assert cli.mail_show([str(FULL_ID), str(PARTIAL_ID), "6"]) == 1
    captured = capsys.readouterr()
    first, second = captured.out.split("\n\n---\n")
    assert first.startswith('---\nversion: 1\nid: 5\nmessage_id: "<full@example.org>"')
    assert first.endswith("~~~~text\nPlease transfer the data.\n~~~~")
    assert second.startswith("version: 1\nid: 347852\n")
    assert "- numbers.tsv (text/tab-separated-values, 16 B)" in second
    assert "Message 6 has no file" in captured.err


def test_mail_show_writes_files(tmp_path, capsys):
    assert cli.mail_show([str(FULL_ID), "-o", str(tmp_path / "md"), "-q"]) == 0
    path = tmp_path / "md" / f"{FULL_ID}.md"
    assert capsys.readouterr().out == f"{path}\n"
    assert "Please transfer the data." in path.read_text()


def test_expand_ids_skips_header_and_blank_lines():
    stdin = io.StringIO("id\tdate\n12\t2026-11-01\n\n<a@b>\n")
    assert cli.expand_ids(["3", "-"], stdin) == ["3", "12", "<a@b>"]


def test_write_rows_flattens_whitespace():
    out = io.StringIO()
    cli.write_rows(
        [{"a": "x\ty\nz", "b": None, "c": True}], ("a", "b", "c"), False, out
    )
    assert out.getvalue() == "a\tb\tc\nx y z\t\t1\n"
