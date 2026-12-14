# apple-mail-tools

Small Unix-style tools for Apple Mail: one console script per verb with a
Python API behind each, usable from scripts, notebooks, and by an AI
assistant.

**Verified on Exchange.** Every finding below about the store and about
scripting Mail was made on an Exchange account. Other account types
(IMAP, iCloud) are expected to work but are unverified; say so rather than
assume. Gmail label mailboxes are refused (see below).

Machine-specific instructions (which account is production, which
messages are set aside for testing) belong in `CLAUDE.local.md`, which is
not tracked.

See `PLAN.md` for what is left to do.

---

## Repo structure

```
apple-mail-tools/
├── CLAUDE.md
├── PLAN.md
├── README.md
├── pyproject.toml
├── src/apple_mail_tools/
│   ├── __init__.py   # public API re-exports
│   ├── cli.py        # every console script
│   ├── store.py      # MailStore: read-only queries on the Envelope Index
│   ├── config.py     # ~/.config/apple-mail-tools/config.toml
│   ├── emlx.py       # locate, read and reassemble .emlx message files
│   ├── render.py     # a message as Markdown (pure: Message + bytes -> text)
│   └── actions.py    # move, flag, open, draft: AppleScript via osascript
└── tests/
    ├── conftest.py          # fake Mail store built in tmp_path
    ├── test_cli.py          # read tools
    ├── test_cli_write.py    # write tools, osascript replaced by a recorder
    ├── test_store.py
    ├── test_config.py
    ├── test_emlx.py
    ├── test_render.py
    ├── test_actions.py      # the generated AppleScript
    └── test_integration.py  # real Mail store, read-only; --run-integration
```

---

## Design principles

**Reads go straight to Mail's own store**: the `Envelope Index` SQLite
database plus `.emlx` files. No separate index, no MCP server. The database
is always opened read-only (`mode=ro`); nothing here ever writes to
`~/Library/Mail`.

**Writes go through AppleScript** via `osascript`, in `actions.py` only.
Every write tool has `--dry-run`; `mail-mv` also previews and asks, with
`--yes` to skip the question (required when there is no terminal). There
are no send and no delete commands, and none should be added without asking.

**IDs are confined to one account.** Every tool that takes IDs drops
messages outside `--account`, so a stray row ID cannot touch other mail.

**Hidden messages are not there.** Subjects matching `hide_subjects` in
the config file (case-insensitive substrings, e.g. `[secure]`) are left
out in SQL by `MailStore`: in `messages()`, so `LIMIT` still fills, and
in `get()` and Message-ID lookup, so no tool, write tools included, can
reach them. Not-found errors then add ", or it is hidden" and never
name a hidden row ID. Keep it fail-closed: no CLI flag or environment
variable may turn it off, and an unusable config file is an error.
New queries that return messages must apply `_visible_clause()`.
Tests point `config.default_path` at `tmp_path` (autouse fixture).

**No runtime dependencies.** Standard library only: `sqlite3`, `email`,
`argparse`, `tomllib`.

**Plumbing, not porcelain.** Each tool does one thing and composes through
pipes. No LLM calls, no state store, no TUI.

**Function ordering:** top-down. Entry points first, helpers below.

---

## Commands

| Command | Does |
|---|---|
| `mail-folders` | full nested mailbox paths with counts |
| `mail-ls` | list N messages by mailbox, date, sender, subject, state, sort |
| `mail-fetch ID...` | write `<ID>.eml`; `--attachments` extracts them too |
| `mail-show ID...` | Markdown: frontmatter, body text, attachment list |
| `mail-mv -t DEST ID...` | move messages, after a preview and a question |
| `mail-flag ID...` | flag red, `--color`, `--clear`, `--read`, `--unread` |
| `mail-open ID...` | show messages in Mail (`message://` URL) |
| `mail-draft [FILE]` | save a text or HTML draft, `--attach`; never sends |
| `mail-reply ID [FILE]` | save a reply draft: text, signature, quote; `--all`, `--no-quote` |
| `mail-help TOOL` | another command's `--help` (`flag` or `mail-flag`); never runs it |

`mail-help` exists so an assistant's permission settings can allow it
while the write tools stay on an ask list: an ask rule on `mail-flag`
also catches `mail-flag --help`. It calls the tool's entry point with
`--help` in-process, relying on argparse exiting before any work, and
its tool list (`help_targets`) is tested against `[project.scripts]`.

Conventions:

- **Output** is TSV with a header, message ID in column 1. `--json` prints
  JSON lines with more fields (`message_id`, `size`, `date_sent`, ...).
  `mail-ls --json` adds `to` and `cc` from the `recipients` table
  (type 0 To, 1 Cc).
- **Message identity**: the printed ID is the row ID in the Envelope Index.
  Tools accept a row ID or an RFC `Message-ID`. A `Message-ID` stored in
  several mailboxes resolves to every copy. **A moved message gets a new row
  ID**, as does a re-saved draft, so use the `Message-ID` to follow a
  message across a move.
- **`-` as an ID** reads IDs from stdin, taking column 1 and skipping the
  header, so `mail-ls ... | mail-fetch -` works.
- **Account**: `--account` (name or UUID), else `$APPLE_MAIL_TOOLS_ACCOUNT`,
  else the only non-`local` account (`MailStore.account()` with no name);
  several and none named is an error listing them.
- **Mailbox**: `mail-ls` defaults to `Inbox`. Paths are the full nested path
  (`Projects/Big Deal`); case is ignored when that is unambiguous.
- **Dates** print as ISO 8601 in local time with offset. `--since` and
  `--until` take `YYYY-MM-DD` (whole days, both inclusive) or a local time.
- **Errors** go to stderr prefixed with the program name; exit status 1.

---

## Mail's on-disk store

Location: `~/Library/Mail/V<n>/` (currently `V10`). The terminal needs Full
Disk Access.

### Envelope Index (`MailData/Envelope Index`)

- `messages`: `ROWID`, `sender` → `addresses`, `subject` → `subjects`,
  `subject_prefix` ("Re: "), `mailbox` → `mailboxes`, `global_message_id` →
  `message_global_data.ROWID`, `date_received`, `date_sent`, `read`,
  `flagged`, `flags`, `deleted`, `size`.
- `message_global_data.message_id_header` is the RFC `Message-ID`, normally
  with angle brackets. About a third of rows have none.
- `mailboxes.url` is `<scheme>://<account-uuid>/<percent-encoded path>`;
  schemes are `ews`, `imap`, `local`.
- **Dates are Unix seconds.**
- **Flag colours**: `(flags >> 39) & 7` is AppleScript's `flag index`: 0-6
  is red, orange, yellow, green, blue, purple, gray. It only means something
  when `flagged` is 1. The `flag_color` column does not track it: it stayed
  1 while the index was set to each of 0-6.
- **Subjects sort without their prefix**: the full subject is
  `subject_prefix || subjects.subject`. `subject_prefix` is NULL, not
  empty, for about 70% of messages, so it needs `coalesce` in SQL.
- **Label mailboxes**: a mailbox with a non-null `source` is a Gmail-style
  label whose messages live in the source mailbox. Exchange has none;
  `MailStore.messages` refuses them rather than return nothing.

### Account names

The Envelope Index only knows account UUIDs. Names come from
`~/Library/Accounts/Accounts4.sqlite` (`ZACCOUNT.ZACCOUNTDESCRIPTION`,
falling back to the parent account's). If that database cannot be read, the
UUID is the name.

### Message files

- Mailbox `A/B C` is `V<n>/<account-uuid>/A.mbox/B C.mbox/`, holding one
  `<uuid>/Data/` directory.
- A message is `Data/<d1>/<d2>/.../Messages/<ROWID>.emlx` or
  `<ROWID>.partial.emlx`, where the digit directories are the digits of
  `ROWID // 1000`, reversed (347852 → `Data/7/4/3/`). Below 1000 there are
  none.
- **`.emlx`**: a byte count on line 1, that many bytes of RFC 822 message,
  then a property list.
- **`.partial.emlx`**: parts kept outside the file have their headers, an
  `X-Apple-Content-Length` header and an empty body. The content is in
  `Data/.../Attachments/<ROWID>/<part number>/<one file>`, where the part
  number is IMAP-style (`2`, `1.2`). A `message/rfc822` part's file is the
  raw embedded message. `emlx.restore_attachments` puts them back.
- If a part's file is absent, `mail-fetch` warns `part N is not on disk` and
  writes what exists.

---

## Rendered messages (`mail-show`)

The cheap way to read mail in bulk; prefer it to `mail-fetch` unless the
raw message or the attachments are needed. The format:

- **YAML frontmatter**: `version`, `id`, `message_id`, `subject`, `from`,
  `to`, `cc`, `date`, `mailbox`, `read`, `flag`. Every string is
  double-quoted. `RENDER_VERSION` changes only when the structure does.
- **Body** in a tilde fence (`~~~~text`), sized to outgrow any tildes in the
  body, so mail content can never be mistaken for the document's structure.
  It is the text/plain part, or the HTML part reduced to text when there is
  no usable plain part. An empty body renders as `*No text body*`.
- **`**Attachments**`**: one bullet per named part with type and size.
  Inline images (mostly signature logos) are only counted.
- Tidying: Proofpoint URL Defense links (v3, and the v2 links nested in
  them) and Outlook safelinks are unwrapped, SharePoint `xsdata`/`sdata`
  tracking parameters and `[cid:...]` stubs are dropped, HTML entities in
  a plain part (`&#39;`, `&lt;`) are decoded, blank lines collapse. Spacing inside a line is kept, because pasted tables need it.
- `--trim-quotes` cuts at the first earlier message (Outlook `From:`/`Sent:`
  block, `On ... wrote:`, `-----Original Message-----`), drops `>` lines,
  and notes `*Quoted text trimmed: N lines*`. A message that would be left
  empty, such as a bare forward, is kept whole. It is a heuristic and
  opt-in.

Rendering 3,300 real messages (newest, oldest and largest) raised no errors.

---

## Scripting Mail (verified 2026-11-16, Exchange)

The terminal needs Automation permission to control Mail.

- **Lookup**: `first message of mailbox "A/B" of account id "<uuid>" whose
  id is N` works with the row ID and the slash-separated nested path. It
  took 0.3 s in the 4,556-message Inbox and 0.8 s in a 12,492-message
  mailbox; the first call after Mail has been idle took 10 s.
- **Flag**: `set flag index of m to N` (0-6, -1 clears) and
  `set read status of m`. The database follows within a few seconds.
- **Move**: `move m to mailbox ...` takes 0.4 s and gives the message a new
  row ID. Moves are refused across accounts. `mail-mv --print-ids` finds the
  new row by `Message-ID` among rows newer than the move, waiting up to 15 s
  for the database.
- **Draft**: `make new outgoing message`, then `set content` or
  `set html content` (which does work), recipients, attachments.
  - The compose window must be visible: an invisible compose object is
    never released, and neither `close` nor `delete` removes it.
  - `close window 1 saving yes` is what saves the draft. An explicit `save`
    returns before an attachment is stored, and closing the window after it
    loses the whole draft.
  - A script that fails midway leaves an unsaved window, so the script
    closes it (`saving no`) before re-raising.
  - Mail adds the signature and its usual Bcc-to-self; HTML lands inside a
    styled `<blockquote>` wrapper.
  - The body is read from a temporary file, not embedded in the script.
- **Reply** (probed 2026-11-17): `reply m opening window yes`
  returns an outgoing message with the recipients, `Re:` subject,
  `In-Reply-To`/`References`, sender and Bcc-to-self all set, and the
  window named after the subject.
  - Saving differs from a new draft: `close window 1 saving yes` alone
    discards a reply. `save r`, a pause, then `close window 1 saving yes`
    leaves exactly one draft.
  - Mail's quoted original is invisible to AppleScript (`content` reads
    empty, 0 paragraphs), and any write to the body drops it: both
    `set content` and `make new paragraph at before first paragraph`
    save only the new text plus the signature. Left untouched, the saved
    reply has signature, `On ... wrote:`, then the original.
  - So the quote has to be built from the stored original and written
    with the reply text.
  - Mail appends its signature after whatever body is written, which
    puts it below a built quote. Instead: read `content of (message
    signature of r)`, `set message signature of r to missing value`, and
    write text, signature, quote. Headers are unaffected. A message with
    no signature makes `message signature of r` an error.
  - `mail-reply` does exactly this, quoting `render.body_text` of the
    original under `On <date sent>, <sender> wrote:`. Verified by hand
    (2026-11-17); `with reply to all` is not yet tried on real mail.

Write tools are not exercised by the test suite against real Mail. Test
them by hand, and only on messages the user has set aside for it
(`CLAUDE.local.md` may name them). Their row IDs change with every move.

---

## Testing

```bash
uv run pytest                     # unit tests against a fake store
uv run pytest --run-integration   # also read the real Mail store
uv run ruff check
uv run ruff format
uv run ty check
```

`tests/conftest.py` builds a fake `~/Library/Mail` in `tmp_path`: an Envelope
Index with only the columns the code reads, an accounts database, one full
`.emlx` and one `.partial.emlx` with its attachment. CLI tests monkeypatch
`cli.MailStore` to point at it. Integration tests assert on structure only,
since they read whatever mail is on the machine. They use the default
account, so on a Mac with several server accounts set
`APPLE_MAIL_TOOLS_ACCOUNT` first.
