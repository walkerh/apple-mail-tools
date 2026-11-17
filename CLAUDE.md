# mail-tools

Small Unix-style tools for Apple Mail, modelled on `../request-tracker-tools/`:
one console script per verb with a Python API behind each, usable from
scripts, notebooks, and by Claude as an assistant.

See `PLAN.md` for what is built, what is next, and the open findings about
the write side.

---

## Repo structure

```
mail-tools/
├── CLAUDE.md
├── PLAN.md
├── README.md
├── pyproject.toml
├── src/mail_tools/
│   ├── __init__.py   # public API re-exports
│   ├── cli.py        # console scripts: mail-folders, mail-ls, mail-fetch
│   ├── store.py      # MailStore: read-only queries on the Envelope Index
│   └── emlx.py       # locate, read and reassemble .emlx message files
└── tests/
    ├── conftest.py          # fake Mail store built in tmp_path
    ├── test_cli.py
    ├── test_store.py
    ├── test_emlx.py
    └── test_integration.py  # real Mail store; needs --run-integration
```

---

## Design principles

**Reads go straight to Mail's own store**: the `Envelope Index` SQLite
database plus `.emlx` files. No separate index, no MCP server. The database
is always opened read-only (`mode=ro`); nothing here ever writes to
`~/Library/Mail`.

**Writes go through AppleScript/JXA** via `osascript` (not built yet). Every
write tool gets `--dry-run`; `mail-mv` also gets a preview and confirmation
prompt with `--yes` to skip it. There are no send and no delete commands.

**No runtime dependencies.** Standard library only: `sqlite3`, `email`,
`argparse`.

**Plumbing, not porcelain.** Each tool does one thing and composes through
pipes. No LLM calls, no state store, no TUI.

**Function ordering:** top-down. Entry points first, helpers below.

---

## Commands

| Command | Does |
|---|---|
| `mail-folders` | accounts and full nested mailbox paths with counts |
| `mail-ls` | list N messages by mailbox, date, sender, subject, state, sort |
| `mail-fetch ID...` | write `<ID>.eml`; `--attachments` extracts them too |

Conventions:

- **Output** is TSV with a header, message ID in column 1. `--json` prints
  JSON lines with more fields (`message_id`, `size`, `date_sent`, ...).
- **Message identity**: the printed ID is the row ID in the Envelope Index.
  Tools accept a row ID or an RFC `Message-ID`. A `Message-ID` stored in
  several mailboxes resolves to every copy.
- **`-` as an ID** reads IDs from stdin, taking column 1 and skipping the
  header, so `mail-ls ... | mail-fetch -` works.
- **Account**: `mail-ls` defaults to `$MAIL_TOOLS_ACCOUNT`, else `Exchange`.
  `--account` takes a name or UUID. `mail-folders` lists every account.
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
  `flagged`, `flag_color`, `deleted`, `size`.
- `message_global_data.message_id_header` is the RFC `Message-ID`, normally
  with angle brackets. About a third of rows have none.
- `mailboxes.url` is `<scheme>://<account-uuid>/<percent-encoded path>`;
  schemes are `ews`, `imap`, `local`.
- **Dates are Unix seconds.**
- **Flag colours**: `flag_color` 0-6 is red, orange, yellow, green, blue,
  purple, gray, and only means something when `flagged` is 1.
- **Subjects sort without their prefix**: the full subject is
  `subject_prefix || subjects.subject`.
- **Gmail labels**: a mailbox with a non-null `source` is a label. Its
  messages are stored in the source mailbox (`[Gmail]/All Mail`) and tied to
  the label by the `labels` table. `mail-ls` on a label therefore reports
  `[Gmail]/All Mail` in the mailbox column.

### Account names

The Envelope Index only knows account UUIDs. Names come from
`~/Library/Accounts/Accounts4.sqlite` (`ZACCOUNT.ZACCOUNTDESCRIPTION`); IMAP
accounts have none of their own, so the parent account's is used ("Google",
"iCloud"). If that database cannot be read, the UUID is the name.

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
- Over IMAP, Mail may not have downloaded a part at all, body text included.
  `mail-fetch` then warns `part N is not on disk` and writes what exists.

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
since they read whatever mail is on the machine.
