"""Rendering messages as Markdown."""

import email
from email import policy

from apple_mail_tools import render_message
from apple_mail_tools.render import (
    body_text,
    html_to_text,
    list_attachments,
    quote_original,
    trim_quoted,
)

from .conftest import FULL_EML, FULL_ID, PARTIAL_EML, PARTIAL_ID

HTML_ONLY = b"""\
From: a@example.org
Content-Type: text/html; charset=utf-8

<html><head><style>p {color: red}</style><title>ignored</title></head>
<body><p>Hello&nbsp;<b>there</b>,</p>
<ul><li>one</li><li>two</li></ul>
<table><tr><th>Ticket</th><th>Status</th></tr><tr><td>#1</td><td>open</td></tr></table>
<p>See <a href="https://example.org/doc">the doc</a> or
<a href="https://example.org/">https://example.org</a>.</p>
<script>alert(1)</script></body></html>
"""

REPLY = """\
Sounds good, go ahead.

> inline quote of yours

Thanks,
Ada

From: Bob Stone <bob@example.org>
Sent: Monday, November 2, 2026 9:00 AM
To: Ada <ada@example.org>
Subject: Plan

Here is the plan.
"""


def parse(raw: bytes):
    return email.message_from_bytes(raw, policy=policy.default)


def test_render_full_message(store):
    message = store.get([FULL_ID])[0]
    assert (
        render_message(message, FULL_EML)
        == f"""\
---
version: 1
id: 5
message_id: "<full@example.org>"
subject: "Transfer request"
from: "Ada via RT <rt@example.org>"
to: ["team@example.org"]
cc: []
date: "{message.date.isoformat("T", "seconds")}"
mailbox: "Inbox"
read: true
flag: ""
---

~~~~text
Please transfer the data.
~~~~
"""
    )


def test_render_lists_attachments_of_partial_message(store):
    message = store.get([PARTIAL_ID])[0]
    rendered = render_message(message, PARTIAL_EML)
    assert "~~~~text\nNumbers attached.\n~~~~\n" in rendered
    assert rendered.endswith(
        "**Attachments**\n- numbers.tsv (text/tab-separated-values, 16 B)\n"
    )


def test_render_notes_trimmed_quotes(store):
    message = store.get([FULL_ID])[0]
    raw = b"From: a@example.org\n\n" + REPLY.encode()
    rendered = render_message(message, raw, trim_quotes=True)
    assert "~~~~text\nSounds good, go ahead.\n\nThanks,\nAda\n~~~~\n" in rendered
    assert "*Quoted text trimmed: 8 lines*" in rendered


def test_render_without_a_body(store):
    message = store.get([FULL_ID])[0]
    assert "*No text body*" in render_message(message, b"From: a@b\n\n")


def test_body_fence_outgrows_tildes_in_the_body(store):
    message = store.get([FULL_ID])[0]
    rendered = render_message(message, b"From: a@b\n\nabove\n~~~~~\nbelow\n")
    assert "~~~~~~text\nabove\n~~~~~\nbelow\n~~~~~~\n" in rendered


def test_body_text_prefers_plain_but_falls_back_to_html():
    both = (
        b'Content-Type: multipart/alternative; boundary="B"\n\n'
        b"--B\nContent-Type: text/plain\n\n%s\n"
        b"--B\nContent-Type: text/html\n\n<p>from html</p>\n--B--\n"
    )
    assert body_text(parse(both % b"from plain")) == "from plain"
    assert body_text(parse(both % b"")) == "from html"


def test_body_text_survives_an_unknown_charset():
    raw = b"Content-Type: text/plain; charset=x-nonsense\n\ncaf\xc3\xa9\n"
    assert body_text(parse(raw)) == "café"


def test_body_text_tidies_whitespace_and_safelinks():
    raw = (
        b"Content-Type: text/plain; charset=utf-8\n\n"
        b"one  \r\n\r\n\r\n\r\ntwo\xc2\xa0three\r\n"
        b"https://nam10.safelinks.protection.outlook.com/"
        b"?url=https%3A%2F%2Fexample.org%2Fa%3Fb%3D1&data=05%7C02&reserved=0\r\n"
    )
    assert body_text(parse(raw)) == "one\n\ntwo three\nhttps://example.org/a?b=1"


def test_body_text_decodes_entities_in_plain_text():
    raw = (
        b"Content-Type: text/plain; charset=utf-8\n\n"
        b"Barista&#39;s choice &amp; more &#x263A; at InTouch&lt;https://x.org/a ;\n"
        b"AT&T; R&D &unknownentity; a & b &amp\n"
    )
    assert body_text(parse(raw)) == (
        "Barista's choice & more ☺ at InTouch<https://x.org/a ;\n"
        "AT&T; R&D &unknownentity; a & b &amp"
    )


def test_body_text_unwraps_proofpoint_links():
    raw = (
        b"Content-Type: text/plain; charset=utf-8\n\n"
        b"plain https://urldefense.com/v3/__https://example.org/a__;!!G!x-1_$\n"
        b"run https://urldefense.com/v3/__https://example.org/a**Bb__;eHl6!!G!h$\n"
        # v3 around a safelink around v2, as a gateway may deliver Outlook mail
        b"nested <https://urldefense.com/v3/__https://nam10.safelinks.protection"
        b".outlook.com/?url=https*3A*2F*2Furldefense.proofpoint.com*2Fv2*2Furl"
        b"*3Fu*3Dhttps-3A__example.org_page_*26d*3DDwMFAg&data=05*7C02&reserved=0"
        b"__;JSUlJSUlJSUlJQ!!G!h$>\n"
        # a safelink around v3, as external mail arrives
        b"outer https://nam10.safelinks.protection.outlook.com/?url=https%3A%2F%2F"
        b"urldefense.com%2Fv3%2F__https%3A%2F%2Fexample.org%2Fo__%3B!!G!h%24"
        b"&data=05%7C02\n"
        b"path https://nam10.safelinks.protection.outlook.com/ap/t-12345678/"
        b"?url=https%3A%2F%2Fexample.org%2Fm&data=05\n"
        b"bad https://urldefense.com/v3/__https://example.org/a*b*c__;Og!!G!h$\n"
    )
    assert body_text(parse(raw)) == (
        "plain https://example.org/a\n"
        "run https://example.org/axyzb\n"
        "nested <https://example.org/page/>\n"
        "outer https://example.org/o\n"
        "path https://example.org/m\n"
        "bad https://urldefense.com/v3/__https://example.org/a*b*c__;Og!!G!h$"
    )


def test_body_text_drops_tracking_parameters_and_image_stubs():
    raw = (
        b"Content-Type: text/plain; charset=utf-8\n\n"
        b"Open <https://x.sharepoint.com/:x:/g/doc?e=4&nav=&xsdata=MDV8&sdata=Nm%3d>\n"
        b"file.csv<https://x.sharepoint.com/f?xsdata=MDV8&sdata=N08y>\xe2\x80\x8b\n"
        b"[cid:9d6b6df3-b379]\n"
        b"col1\tcol2   col3\n"
    )
    assert body_text(parse(raw)) == (
        "Open <https://x.sharepoint.com/:x:/g/doc?e=4&nav=>\n"
        "file.csv<https://x.sharepoint.com/f>\n"
        "\n"
        "col1\tcol2   col3"
    )


def test_html_to_text():
    assert body_text(parse(HTML_ONLY)) == (
        "Hello there,\n\n"
        "- one\n"
        "- two\n\n"
        "Ticket | Status\n"
        "#1 | open\n\n"
        "See the doc <https://example.org/doc> or https://example.org."
    )


def test_html_to_text_keeps_preformatted_lines():
    assert html_to_text("<pre>a\n  b</pre><p>c\n d</p>") == "\na\n  b\n\nc d\n\n"


def test_trim_quoted_outlook_block():
    kept, removed = trim_quoted(REPLY)
    assert kept == "Sounds good, go ahead.\n\nThanks,\nAda"
    assert removed == 8


def test_trim_quoted_on_wrote_and_original_message():
    assert trim_quoted("Yes.\n\nOn Mon, Nov 2, 2026 at 9:00 AM Bob wrote:\n> plan") == (
        "Yes.",
        3,
    )
    wrapped = (
        "Yes.\nOn Mon, Nov 2, 2026 at 9:00 AM Bob Stone\n<bob@example.org> wrote:\n> x"
    )
    assert trim_quoted(wrapped) == ("Yes.", 3)
    assert trim_quoted("Yes.\n-----Original Message-----\nFrom: Bob") == ("Yes.", 2)


def test_trim_quoted_leaves_unquoted_and_forwarded_text_alone():
    plain = "From: the top of my head, this is fine.\nNo quotes here."
    assert trim_quoted(plain) == (plain, 0)
    forward = "From: Bob\nSent: Monday\nSubject: Plan\n\nThe plan."
    assert trim_quoted(forward) == (forward, 0)


def test_list_attachments_counts_inline_images():
    raw = (
        b'Content-Type: multipart/mixed; boundary="B"\n\n'
        b"--B\nContent-Type: text/plain\n\nbody\n"
        b'--B\nContent-Type: image/png; name="logo.png"\n'
        b"Content-Disposition: inline\n\nxx\n"
        b'--B\nContent-Type: image/png; name="scan.png"\n'
        b'Content-Disposition: attachment; filename="scan.png"\n'
        b"Content-Transfer-Encoding: base64\nX-Apple-Content-Length: 4000\n\n\n"
        b'--B\nContent-Type: application/pdf; name="=?utf-8?q?r=C3=A9sum=C3=A9.pdf?="\n'
        b"Content-Disposition: attachment\n\n12345\n"
        b"--B--\n"
    )
    attachments, inline_images = list_attachments(parse(raw))
    assert inline_images == 1
    assert [(a.name, a.content_type, a.size) for a in attachments] == [
        ("scan.png", "image/png", 3000),
        ("résumé.pdf", "application/pdf", 5),
    ]


def test_quote_original(store):
    message = store.get([FULL_ID])[0]
    raw = FULL_EML.replace(b"the data.\n", b"the data.\n\nThanks\n")
    assert quote_original(message, raw) == (
        "On Nov 2, 2026, at 08:59, Ada via RT <rt@example.org> wrote:\n"
        "\n"
        "> Please transfer the data.\n"
        ">\n"
        "> Thanks\n"
    )
