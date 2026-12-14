"""mail-mv, mail-flag and mail-open, with osascript replaced by a recorder."""

import io
import sqlite3

import pytest

from apple_mail_tools import actions, cli

from .conftest import FULL_ID, PARTIAL_ID

pytestmark = pytest.mark.usefixtures("cli_store")


@pytest.fixture
def terminal(monkeypatch):
    """Make stdin look like a terminal; returns the list of answers to give."""
    answers = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: answers.pop(0))
    return answers


def test_mail_mv_previews_and_moves_after_yes(scripts, terminal, capsys):
    terminal.append("y")
    assert cli.mail_mv(["-t", "Projects", str(FULL_ID), "6"]) == 0
    err = capsys.readouterr().err
    assert "5\t2026-11-02T09:00" in err
    assert "Transfer request" in err
    assert len(scripts) == 1
    assert "repeat with rowRef in {5, 6}" in scripts[0]


def test_mail_mv_does_nothing_when_declined(scripts, terminal, capsys):
    terminal.append("")
    assert cli.mail_mv(["-t", "Projects", "6"]) == 1
    assert scripts == []
    assert "Nothing moved" in capsys.readouterr().err


def test_mail_mv_dry_run(scripts, capsys):
    assert cli.mail_mv(["-n", "-t", "projects/big deal", "6"]) == 0
    assert scripts == []
    assert "Would move 1 message to Projects/Big Deal" in capsys.readouterr().err


def test_mail_mv_needs_yes_without_a_terminal(scripts, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.mail_mv(["-t", "Projects", "6"]) == 1
    assert scripts == []
    assert "pass --yes" in capsys.readouterr().err

    assert cli.mail_mv(["--yes", "-t", "Projects", "6"]) == 0
    assert len(scripts) == 1


def test_mail_mv_skips_messages_already_there(scripts, capsys):
    args = ["--yes", "-t", "Projects/Big Deal", str(PARTIAL_ID), "999"]
    assert cli.mail_mv(args) == 1
    assert scripts == []
    err = capsys.readouterr().err
    assert "message 347852 is already in Projects/Big Deal" in err
    assert "No message with ID 999" in err


def test_mail_mv_prints_new_ids(mail_dir, monkeypatch, capsys):
    def fake_move(script):
        # Mail gives a moved message a new row in the target mailbox.
        db = sqlite3.connect(mail_dir / "V10" / "MailData" / "Envelope Index")
        db.execute("UPDATE messages SET ROWID = 500000, mailbox = 2 WHERE ROWID = 6")
        db.commit()
        db.close()
        return ""

    monkeypatch.setattr(actions, "_run_osascript", fake_move)
    assert cli.mail_mv(["--yes", "--print-ids", "-t", "Projects", "6"]) == 0
    assert capsys.readouterr().out == "500000\n"


def test_mail_mv_reports_ids_it_cannot_follow(scripts, monkeypatch, capsys):
    monkeypatch.setattr(cli, "NEW_ID_TIMEOUT", 0)
    assert cli.mail_mv(["--yes", "-p", "-t", "Projects", "6", "7"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "message 6: new ID not found" in captured.err
    assert "message 7: new ID not found" in captured.err


def test_ids_from_another_account_are_refused(scripts, capsys):
    assert cli.mail_mv(["--yes", "-t", "Projects", "9"]) == 1
    assert cli.mail_flag(["9"]) == 1
    assert scripts == []
    assert capsys.readouterr().err.count("No message 9 in account Exchange") == 2


def test_mail_mv_unknown_target(scripts, capsys):
    assert cli.mail_mv(["--yes", "-t", "Nope", "6"]) == 1
    assert scripts == []
    assert "No mailbox 'Nope'" in capsys.readouterr().err


def test_mail_mv_reports_applescript_failures(monkeypatch, capsys):
    monkeypatch.setattr(actions, "_run_osascript", lambda script: "6: Can't get it.")
    assert cli.mail_mv(["--yes", "-t", "Projects", "6"]) == 1
    assert ": message 6: Can't get it." in capsys.readouterr().err


def test_mail_flag_defaults_to_red(scripts):
    assert cli.mail_flag(["6"]) == 0
    assert "set flag index of m to 0" in scripts[0]
    assert "read status" not in scripts[0]


def test_mail_flag_colour_and_read(scripts):
    assert cli.mail_flag(["--color", "purple", "--unread", "6"]) == 0
    assert "set flag index of m to 5" in scripts[0]
    assert "set read status of m to false" in scripts[0]


def test_mail_flag_read_alone_leaves_the_flag(scripts):
    assert cli.mail_flag(["--read", "6"]) == 0
    assert "flag index" not in scripts[0]
    assert "set read status of m to true" in scripts[0]


def test_mail_flag_clear(scripts):
    assert cli.mail_flag(["--clear", "6"]) == 0
    assert "set flag index of m to -1" in scripts[0]


def test_mail_flag_dry_run(scripts, capsys):
    assert cli.mail_flag(["-n", "--clear", "--read", "6"]) == 0
    assert scripts == []
    assert "Would clear flag, mark read: 6\tRe: Lunch" in capsys.readouterr().err


def test_mail_draft_from_html_file(scripts, tmp_path):
    body = tmp_path / "report.html"
    body.write_text("<p>Hello</p>")
    args = ["-s", "Report", "--to", "a@example.org", "--to", "b@example.org", str(body)]
    assert cli.mail_draft(args) == 0
    assert "set html content to bodyText" in scripts[0]
    assert 'address:"b@example.org"' in scripts[0]


def test_mail_draft_from_stdin_is_plain_text(scripts, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("Hello\n"))
    assert cli.mail_draft(["-s", "Note"]) == 0
    assert "set content to bodyText" in scripts[0]


def test_mail_draft_dry_run(scripts, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("<b>Hi</b>"))
    assert cli.mail_draft(["-n", "--html", "-s", "Note", "--cc", "c@example.org"]) == 0
    assert scripts == []
    err = capsys.readouterr().err
    assert "Would draft in Exchange: 'Note'" in err
    assert "cc: c@example.org" in err
    assert "9 characters of HTML" in err


def test_mail_draft_unreadable_body(scripts, capsys, tmp_path):
    assert cli.mail_draft([str(tmp_path / "missing.txt")]) == 1
    assert scripts == []
    assert "Cannot read" in capsys.readouterr().err


def test_mail_open_opens_each_message(monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "open_message", opened.append)
    assert cli.mail_open(["6"]) == 0
    assert [message.id for message in opened] == [6]


def test_mail_reply_quotes_the_original(monkeypatch):
    replies = []
    monkeypatch.setattr(cli, "create_reply", lambda m, **kw: replies.append((m, kw)))
    monkeypatch.setattr("sys.stdin", io.StringIO("Done.\n"))
    assert cli.mail_reply(["<full@example.org>"]) == 0
    ((message, kwargs),) = replies
    assert message.id == FULL_ID
    assert kwargs["body"] == "Done.\n"
    assert kwargs["quote"].endswith("wrote:\n\n> Please transfer the data.\n")
    assert kwargs["reply_all"] is False


def test_mail_reply_all_without_quote(monkeypatch, tmp_path):
    replies = []
    monkeypatch.setattr(cli, "create_reply", lambda m, **kw: replies.append(kw))
    body = tmp_path / "reply.txt"
    body.write_text("Agreed.\n")
    assert cli.mail_reply(["--all", "--no-quote", str(FULL_ID), str(body)]) == 0
    assert replies == [{"body": "Agreed.\n", "quote": "", "reply_all": True}]


def test_mail_reply_dry_run(scripts, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("Done.\n"))
    assert cli.mail_reply(["-n", str(FULL_ID)]) == 0
    assert scripts == []
    err = capsys.readouterr().err
    assert "Would reply: 5\tTransfer request" in err
    assert "from: Ada via RT <rt@example.org>" in err
    assert "body: 6 characters of text" in err
    assert "quote: 1 lines" in err


def test_mail_reply_refuses_other_accounts(scripts, capsys):
    assert cli.mail_reply(["9"]) == 1
    assert scripts == []
    assert "No message 9 in account Exchange" in capsys.readouterr().err


def test_hidden_messages_are_refused_by_write_tools(hide_lunch, scripts, capsys):
    assert cli.mail_reply(["6"]) == 1
    assert cli.mail_flag(["6"]) == 1
    assert cli.mail_mv(["--yes", "-t", "Projects", "<lunch@example.org>"]) == 1
    assert scripts == []
    err = capsys.readouterr().err
    assert err.count("or it is hidden") == 3
    assert "Lunch" not in err
