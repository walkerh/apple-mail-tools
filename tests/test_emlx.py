"""Locating, reading and reassembling .emlx files."""

import email

import pytest

from apple_mail_tools import MailError, find_emlx, load_eml, read_emlx, save_attachments
from apple_mail_tools.emlx import _safe_name, restore_attachments

from .conftest import ATTACHMENT_BYTES, FULL_EML, FULL_ID, PARTIAL_EML, PARTIAL_ID


def leaves(parsed):
    return [part for part in parsed.walk() if not part.is_multipart()]


def test_load_eml_returns_full_message_untouched(store):
    message = store.get([FULL_ID])[0]
    assert load_eml(store, message) == FULL_EML


def test_load_eml_restores_partial_attachments(store):
    message = store.get([PARTIAL_ID])[0]
    parsed = email.message_from_bytes(load_eml(store, message))
    text, attachment = leaves(parsed)
    assert text.get_payload(decode=True) == b"Numbers attached.\n"
    assert attachment.get_payload(decode=True) == ATTACHMENT_BYTES
    assert "X-Apple-Content-Length" not in attachment


def test_load_eml_warns_when_attachment_is_missing(store, caplog):
    message = store.get([PARTIAL_ID])[0]
    path = find_emlx(store.root, message)
    (
        path.parent.parent / "Attachments" / str(PARTIAL_ID) / "2" / "numbers.tsv"
    ).unlink()
    parsed = email.message_from_bytes(load_eml(store, message))
    assert "part 2 is not on disk" in caplog.text
    assert leaves(parsed)[1]["X-Apple-Content-Length"] == "22"


def test_find_emlx_shards_by_reversed_thousands(store):
    full, partial = store.get([FULL_ID, PARTIAL_ID])
    assert find_emlx(store.root, full).parts[-3:] == ("Data", "Messages", "5.emlx")
    assert find_emlx(store.root, partial).parts[-6:] == (
        "Data",
        "7",
        "4",
        "3",
        "Messages",
        "347852.partial.emlx",
    )


def test_find_emlx_reports_undownloaded_message(store):
    message = store.get([6])[0]
    with pytest.raises(MailError, match="Message 6 has no file in Inbox"):
        find_emlx(store.root, message)


def test_read_emlx_rejects_other_files(tmp_path):
    path = tmp_path / "not.emlx"
    path.write_bytes(b"From: x\n\nbody\n")
    with pytest.raises(MailError, match="is not an .emlx file"):
        read_emlx(path)


def test_restore_attachments_numbers_nested_parts(tmp_path):
    nested = PARTIAL_EML.replace(b"XX", b"YY")
    wrapped = (
        b'Content-Type: multipart/mixed; boundary="ZZ"\n\n--ZZ\n'
        + nested
        + b"\n--ZZ--\n"
    )
    parsed = email.message_from_bytes(wrapped)
    assert restore_attachments(parsed, tmp_path) == ["1.2"]

    (tmp_path / "1.2").mkdir()
    (tmp_path / "1.2" / "numbers.tsv").write_bytes(ATTACHMENT_BYTES)
    assert restore_attachments(parsed, tmp_path) == []
    assert leaves(parsed)[1].get_payload(decode=True) == ATTACHMENT_BYTES


def test_embedded_message_is_restored_and_saved(tmp_path):
    parsed = email.message_from_bytes(
        b'Content-Type: multipart/mixed; boundary="XX"\n\n'
        b"--XX\nContent-Type: text/plain\n\nSee the forwarded note.\n"
        b"--XX\nContent-Type: message/rfc822\n"
        b'Content-Disposition: attachment; filename="note.eml"\n'
        b"X-Apple-Content-Length: 30\n\n\n"
        b"--XX--\n"
    )
    assert restore_attachments(parsed, tmp_path) == ["2"]

    (tmp_path / "2").mkdir()
    (tmp_path / "2" / "note.eml").write_bytes(b"Subject: Note\n\nInner body.\n")
    assert restore_attachments(parsed, tmp_path) == []
    reparsed = email.message_from_bytes(parsed.as_bytes())
    assert leaves(reparsed)[1]["Subject"] == "Note"

    saved = save_attachments(reparsed, tmp_path / "out")
    assert [path.name for path in saved] == ["note.eml"]
    assert saved[0].read_bytes() == b"Subject: Note\n\nInner body.\n"


def test_save_attachments_sanitizes_and_deduplicates(tmp_path):
    parsed = email.message_from_bytes(
        b'Content-Type: multipart/mixed; boundary="XX"\n\n'
        b"--XX\nContent-Type: text/plain\n\nbody\n"
        b'--XX\nContent-Disposition: attachment; filename="../../evil.txt"\n\none\n'
        b'--XX\nContent-Disposition: attachment; filename="evil.txt"\n\ntwo\n'
        b'--XX\nContent-Disposition: attachment; filename="=?utf-8?b?w6kudHh0?="\n\n3\n'
        b"--XX--\n"
    )
    saved = save_attachments(parsed, tmp_path / "out")
    assert [path.name for path in saved] == ["evil.txt", "evil-1.txt", "é.txt"]
    assert all(path.parent == tmp_path / "out" for path in saved)
    assert saved[1].read_bytes() == b"two"


def test_safe_name_drops_header_folding():
    assert _safe_name("Show 2027\n | 42nd Annual.eml") == "Show 2027 | 42nd Annual.eml"
    assert _safe_name("..") == "attachment"
