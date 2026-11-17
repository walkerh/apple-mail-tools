# mail-tools

Small Unix-style tools for Apple Mail. They read Mail's own on-disk store
directly, so they are fast, need no separate index, and work while Mail is
closed.

| Command | Does |
|---|---|
| `mail-folders` | list accounts and mailboxes with message counts |
| `mail-ls` | list messages in a mailbox |
| `mail-fetch` | write messages as `.eml` files, optionally with attachments |

Tools that change Mail (move, flag, draft) are planned; see `PLAN.md`.

## Requirements

- macOS with Apple Mail
- Python 3.11+ and `uv`
- **Full Disk Access** for the terminal (System Settings → Privacy &
  Security), so it can read `~/Library/Mail`

## Installation

From a checkout of this repo:

```bash
uv tool install .
```

For development:

```bash
uv sync
uv run mail-ls
```

## Usage

```bash
# Every mailbox in every account, with total and unread counts
mail-folders

# The 20 newest messages in the Inbox
mail-ls

# Unread mail from one sender since a date, in a nested mailbox
mail-ls -m 'Projects/Big Deal' --from rt@ --since 2026-11-01 --unread

# Everything in a mailbox and its sub-mailboxes, oldest first, no limit
mail-ls -m Projects -r -n 0 --reverse

# The whole account, as JSON lines
mail-ls -A --flagged --json

# Fetch by ID (column 1 of mail-ls) or by Message-ID
mail-fetch 388046 '<abc@example.org>' -o out --attachments

# Fetch whatever was listed
mail-ls --since 2026-11-09 -n 0 | mail-fetch - -o vacation
```

`mail-ls` prints TSV with a header:

```
id	date	read	flag	from	subject	mailbox
```

`read` is `1` or `0`; `flag` is the flag colour, or empty. `--json` prints
one JSON object per line with more fields, including the RFC `Message-ID`.

`mail-fetch` writes `<ID>.eml` and prints each path it wrote. With
`--attachments` it also extracts them into `<output-dir>/<ID>/`. If Mail has
not downloaded a message, `mail-fetch` reports it on stderr and exits with
status 1. If only part of a message is missing, it warns and writes the rest.

### Accounts

`mail-ls` uses the account named by `$MAIL_TOOLS_ACCOUNT`, or `Exchange` if
that is unset. `--account` takes an account name as shown by `mail-folders`,
or its UUID.

Gmail labels are listed as mailboxes, but Gmail stores each message once, in
`[Gmail]/All Mail`, so that is what the `mailbox` column shows.

## Python API

```python
from mail_tools import MailStore, load_eml

with MailStore() as store:
    inbox = store.mailbox(store.account("Exchange"), "Inbox")
    for message in store.messages(inbox, unread=True, limit=5):
        print(message.id, message.sender, message.subject)
        eml = load_eml(store, message)  # complete RFC 822 bytes
```

## Tests

```bash
uv run pytest                     # unit tests
uv run pytest --run-integration   # also read the real Mail store
```
