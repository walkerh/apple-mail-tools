"""Render a message as Markdown: headers, body text, attachment list.

This is the cheap way to read mail in bulk. The body is the text/plain part,
or the HTML part reduced to text, with nothing else from the MIME structure.
Rendering is pure: it takes a Message and its RFC 822 bytes and returns text.
"""

from __future__ import annotations

import base64
import email
import html
import re
import string
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage, MIMEPart
from html.parser import HTMLParser
from urllib.parse import unquote

from .store import Message, _iso

#: Structural version of the rendered document, carried in the frontmatter.
#: Bump only when the structure changes: frontmatter keys, fence convention,
#: attachment-block grammar.
RENDER_VERSION = 1

#: Body text is fenced so that a line of it can never be mistaken for the
#: document's own structure. Tildes rather than backticks because stray
#: backticks are common in email and stray tildes are not. (As in rt-tools.)
FENCE_CHAR = "~"
FENCE_INFO = "text"
MIN_FENCE = 4


def render_message(message: Message, raw: bytes, *, trim_quotes: bool = False) -> str:
    """Render one message as Markdown ending with a single newline.

    `raw` is the message's RFC 822 bytes; attachment bodies are not needed.
    `trim_quotes` drops quoted replies and the earlier messages below them.
    """
    parsed = email.message_from_bytes(raw, policy=policy.default)
    assert isinstance(parsed, EmailMessage)
    body = body_text(parsed)
    trimmed = 0
    if trim_quotes:
        body, trimmed = trim_quoted(body)
    sections = [_frontmatter(message, parsed), ""]
    if body:
        sections += [*_fenced(body), ""]
    else:
        sections += ["*No text body*", ""]
    if trimmed:
        sections += [f"*Quoted text trimmed: {trimmed} lines*", ""]
    attachments, inline_images = list_attachments(parsed)
    if attachments or inline_images:
        sections.append("**Attachments**")
        sections += [
            f"- {item.name} ({item.content_type}, {_human_size(item.size)})"
            for item in attachments
        ]
        if inline_images:
            sections.append(f"- {inline_images} inline image(s)")
        sections.append("")
    return "\n".join(sections).rstrip("\n") + "\n"


def body_text(parsed: EmailMessage) -> str:
    """The message's text: the plain part, else the HTML part as text."""
    for subtype in ("plain", "html"):
        part = parsed.get_body(preferencelist=(subtype,))
        if part is None:
            continue
        text = _part_text(part)
        if subtype == "html":
            text = html_to_text(text)
        else:
            text = _unescape_entities(text)
        text = _tidy(text)
        if text:
            return text
    return ""


def html_to_text(html: str) -> str:
    """Reduce HTML to readable text: blocks become lines, links keep URLs."""
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.out)


def trim_quoted(text: str) -> tuple[str, int]:
    """Drop quoted replies; return the remaining text and the lines removed.

    Cuts at the first sign of an earlier message (an Outlook From:/Sent:
    block, "On ... wrote:", "-----Original Message-----") and drops ">" lines
    above it. If nothing would remain, as in a bare forward, the text is
    returned whole.
    """
    lines = text.splitlines()
    cut = next((i for i in range(len(lines)) if _starts_quote(lines, i)), len(lines))
    kept = [line for line in lines[:cut] if not line.lstrip().startswith(">")]
    while kept and set(kept[-1].strip()) <= set("_-"):
        kept.pop()
    if not "".join(kept).strip():
        return text, 0
    return _tidy("\n".join(kept)), len(lines) - len(kept)


def quote_original(message: Message, raw: bytes) -> str:
    """The message's body quoted for a reply, as Mail quotes it.

    An "On <date>, <sender> wrote:" line, a blank line, then the body text
    with every line prefixed by "> " (">" alone for a blank line).
    """
    parsed = email.message_from_bytes(raw, policy=policy.default)
    assert isinstance(parsed, EmailMessage)
    when = message.date_sent or message.date
    attribution = (
        f"On {when:%b} {when.day}, {when.year}, at {when:%H:%M}, {message.sender}"
        if when
        else f"On an unknown date, {message.sender}"
    )
    lines = [f"{attribution} wrote:", ""]
    lines += [f"> {line}" if line else ">" for line in body_text(parsed).split("\n")]
    return "\n".join(lines) + "\n"


def list_attachments(parsed: EmailMessage) -> tuple[list[Attachment], int]:
    """Named parts of a message, and a count of its inline images.

    Inline images are mostly signature logos, so they are only counted.
    """
    attachments = []
    inline_images = 0
    for part in parsed.walk():
        filename = part.get_filename()
        if not filename or part.get_content_maintype() == "multipart":
            continue
        is_attachment = part.get_content_disposition() == "attachment"
        if part.get_content_maintype() == "image" and not is_attachment:
            inline_images += 1
            continue
        name = " ".join(filename.split())
        attachments.append(Attachment(name, part.get_content_type(), _part_size(part)))
    return attachments, inline_images


@dataclass(frozen=True)
class Attachment:
    name: str
    content_type: str
    size: int  # bytes, approximate for parts Mail keeps outside the message


# Helpers

QUOTE_MARKERS = (
    re.compile(r"-{2,}\s*Original Message\s*-{2,}", re.IGNORECASE),
    re.compile(r"On .{8,200} wrote:"),
)
HEADER_BLOCK_LINE = re.compile(r"(Sent|Date|To|Subject):\s")
SAFELINK = re.compile(
    r"https://[\w.-]*safelinks\.protection\.outlook\.com/(?:[\w-]+/)*"
    r"\?url=([^&\s>)]+)[^\s>)]*"
)
# Proofpoint URL Defense v3 replaces characters of the URL with "*" and
# carries the originals, base64-encoded, after "__;". "**" and a length
# character stands for a run of them.
PROOFPOINT_V3 = re.compile(r"https://urldefense\.com/v3/__(\S+?)__;([\w-]*)!\S*?\$")
PROOFPOINT_V3_TOKEN = re.compile(r"\*(\*.)?")
PROOFPOINT_V3_RUN_LENGTHS = {
    char: length
    for length, char in enumerate(
        string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_",
        start=2,
    )
}
# v2 keeps the URL in its u= parameter, with "-" for "%" and "_" for "/".
PROOFPOINT_V2 = re.compile(
    r"https://urldefense\.proofpoint\.com/v2/url\?u=([^&\s>)]+)[^\s>)]*"
)
PROOFPOINT_V2_TRANSLATION = str.maketrans("-_", "%/")
MAX_LINK_LAYERS = 5
# SharePoint links end in long opaque xsdata/sdata tracking parameters.
TRACKING_PARAMETER = re.compile(
    r"[?&]xsdata=[^&\s>)]*(?:&sdata=[^&\s>)]*)?(?=[\s>)]|$)", re.MULTILINE
)
INLINE_IMAGE = re.compile(r"\[cid:[^\]\s]+\]")
# Some senders (Viva Engage digests) put HTML entities in text/plain parts.
# Only complete references with a semicolon count, to spare a stray "&".
ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")


class _TextExtractor(HTMLParser):
    """Collects the text of an HTML document into `out`."""

    SKIPPED = frozenset({"head", "script", "style", "title"})
    PARAGRAPHS = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6"})
    BLOCKS = PARAGRAPHS | frozenset(
        {"blockquote", "div", "hr", "ol", "pre", "table", "ul"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skipping = 0
        self._preformatted = 0
        self._cells_in_row = 0
        self._links: list[tuple[str, int]] = []  # href, index into out

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIPPED:
            self._skipping += 1
        if self._skipping:
            return
        if tag == "br":
            self.out.append("\n")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "tr":
            self._cells_in_row = 0
            self.out.append("\n")
        elif tag in ("td", "th"):
            if self._cells_in_row:
                self.out.append(" | ")
            self._cells_in_row += 1
        elif tag in self.BLOCKS:
            self.out.append("\n")
        if tag == "pre":
            self._preformatted += 1
        if tag == "a":
            self._links.append((dict(attrs).get("href") or "", len(self.out)))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIPPED:
            self._skipping = max(0, self._skipping - 1)
            return
        if self._skipping:
            return
        if tag == "a" and self._links:
            href, start = self._links.pop()
            shown = "".join(self.out[start:])
            if (
                href.startswith(("http://", "https://"))
                and href.rstrip("/") not in shown
            ):
                self.out.append(f" <{href}>")
        if tag == "pre":
            self._preformatted = max(0, self._preformatted - 1)
        if tag in self.PARAGRAPHS:
            self.out.append("\n\n")
        elif tag in self.BLOCKS:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        self.out.append(data if self._preformatted else re.sub(r"\s+", " ", data))


def _frontmatter(message: Message, parsed: EmailMessage) -> str:
    lines = [
        "---",
        f"version: {RENDER_VERSION}",
        f"id: {message.id}",
        f"message_id: {_yaml_scalar(message.message_id or '')}",
        f"subject: {_yaml_scalar(message.subject)}",
        f"from: {_yaml_scalar(message.sender)}",
        f"to: {_yaml_list(_addresses(parsed, 'To'))}",
        f"cc: {_yaml_list(_addresses(parsed, 'Cc'))}",
        f"date: {_yaml_scalar(_iso(message.date) or '')}",
        f"mailbox: {_yaml_scalar(message.mailbox.path)}",
        f"read: {str(message.read).lower()}",
        f"flag: {_yaml_scalar(message.flag or '')}",
        "---",
    ]
    return "\n".join(lines)


def _addresses(parsed: EmailMessage, header: str) -> list[str]:
    """Recipients as "Name <address>", tolerating malformed headers."""
    found = []
    for value in parsed.get_all(header, []):
        addresses = getattr(value, "addresses", ())
        if not addresses:
            found += [" ".join(str(value).split())] if str(value).strip() else []
        for address in addresses:
            name, spec = address.display_name, address.addr_spec
            found.append(f"{name} <{spec}>" if name and spec else name or spec)
    return found


def _fenced(body: str) -> list[str]:
    """Wrap body text in a tilde fence longer than any run of tildes in it."""
    runs = re.findall(rf"^{FENCE_CHAR}{{3,}}", body, re.MULTILINE)
    length = max(MIN_FENCE, max((len(run) for run in runs), default=0) + 1)
    fence = FENCE_CHAR * length
    return [f"{fence}{FENCE_INFO}", body, fence]


def _part_text(part: MIMEPart) -> str:
    """Decode a text part, falling back to UTF-8 for a bad or unknown charset."""
    try:
        content = part.get_content()
        if isinstance(content, str):
            return content
    except (LookupError, UnicodeError, KeyError):
        pass
    payload = part.get_payload(decode=True)
    return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""


def _unescape_entities(text: str) -> str:
    return ENTITY.sub(lambda match: html.unescape(match.group(0)), text)


def _tidy(text: str) -> str:
    """Drop link wrapping and image stubs; normalize whitespace.

    Lines lose trailing spaces and blank lines collapse to one. Spacing
    inside a line is kept, since pasted tables depend on it.
    """
    text = _unwrap_links(text)
    text = TRACKING_PARAMETER.sub("", text)
    text = INLINE_IMAGE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ").replace("​", "")
    lines = [line.strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _unwrap_links(text: str) -> str:
    """Restore URLs wrapped by Proofpoint and Outlook safelinks.

    The layers nest in either order (internal mail has Proofpoint v3 around
    a safelink around v2; external mail a safelink around v3), so peel them
    until nothing changes.
    """
    for _ in range(MAX_LINK_LAYERS):
        unwrapped = PROOFPOINT_V3.sub(_decode_proofpoint_v3, text)
        unwrapped = SAFELINK.sub(lambda match: unquote(match.group(1)), unwrapped)
        unwrapped = PROOFPOINT_V2.sub(_decode_proofpoint_v2, unwrapped)
        if unwrapped == text:
            break
        text = unwrapped
    return text


def _decode_proofpoint_v3(match: re.Match[str]) -> str:
    """The URL inside a v3 link, or the link unchanged if it does not decode."""
    url, encoded = match.groups()
    try:
        originals = base64.urlsafe_b64decode(encoded + "==").decode()
    except (ValueError, UnicodeDecodeError):
        return match.group(0)
    pieces = []
    used = position = 0
    for token in PROOFPOINT_V3_TOKEN.finditer(url):
        run = token.group(1)
        length = PROOFPOINT_V3_RUN_LENGTHS.get(run[-1], 0) if run else 1
        replacement = originals[used : used + length]
        if not length or len(replacement) < length:
            return match.group(0)
        pieces += [url[position : token.start()], replacement]
        used += length
        position = token.end()
    pieces.append(url[position:])
    return "".join(pieces)


def _decode_proofpoint_v2(match: re.Match[str]) -> str:
    return html.unescape(unquote(match.group(1).translate(PROOFPOINT_V2_TRANSLATION)))


def _starts_quote(lines: list[str], index: int) -> bool:
    line = lines[index].strip()
    following = [later.strip() for later in lines[index + 1 : index + 5]]
    if any(marker.fullmatch(line) for marker in QUOTE_MARKERS):
        return True
    # "On <date>, <name> wrote:" wrapped onto a second line.
    if line.startswith("On ") and following and following[0].endswith("wrote:"):
        return len(line) + len(following[0]) < 200
    # Outlook's header block: From: followed closely by Sent:/To:/Subject:.
    if line.startswith("From:"):
        return any(HEADER_BLOCK_LINE.match(later) for later in following)
    return False


def _part_size(part: MIMEPart) -> int:
    """Size in bytes; estimated when Mail keeps the content outside the file."""
    placeholder = part.get("X-Apple-Content-Length")
    if placeholder and str(placeholder).strip().isdigit():
        length = int(str(placeholder))
        encoded = str(part.get("Content-Transfer-Encoding", "")).lower() == "base64"
        return length * 3 // 4 if encoded else length
    if part.get_content_type() == "message/rfc822":
        return len(part.as_bytes())
    payload = part.get_payload(decode=True)
    return len(payload) if isinstance(payload, bytes) else 0


def _human_size(size: int) -> str:
    for unit in ("B", "kB", "MB"):
        if size < 1000:
            return f"{size} {unit}"
        size = round(size / 1000)
    return f"{size} GB"


def _yaml_list(values: list[str]) -> str:
    return f"[{', '.join(_yaml_scalar(value) for value in values)}]"


def _yaml_scalar(value: str) -> str:
    """Quote a value so it survives YAML frontmatter parsing."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
