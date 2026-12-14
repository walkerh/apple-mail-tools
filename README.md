# apple-mail-tools

Small Unix-style tools for Apple Mail. The read tools go straight to Mail's
own on-disk store, so they are fast, need no separate index, and work while
Mail is closed. The write tools script Mail with AppleScript. Nothing here
sends or deletes mail.

| Command | Does |
|---|---|
| `mail-folders` | list mailboxes with message counts |
| `mail-ls` | list messages in a mailbox |
| `mail-fetch` | write messages as `.eml` files, optionally with attachments |
| `mail-show` | render messages as Markdown, for reading |
| `mail-mv` | move messages to another mailbox |
| `mail-flag` | flag or unflag messages, mark them read or unread |
| `mail-open` | show messages in Mail |
| `mail-draft` | save a draft from text or HTML, with attachments |
| `mail-reply` | save a reply draft, quoting the original |
| `mail-help` | print another command's `--help` without running it |

## Requirements

- macOS with Apple Mail
- Python 3.11+ and `uv`
- **Full Disk Access** for the terminal (System Settings → Privacy &
  Security), so it can read `~/Library/Mail`
- **Automation** permission for the terminal to control Mail, for the write
  tools; macOS asks the first time

## Installation

```bash
uv tool install git+https://github.com/walkerh/apple-mail-tools
```

Or from a checkout of this repo, `uv tool install .`. For development:

```bash
uv sync
uv run mail-ls
```

## Safety

- **Reads never write.** The read tools open Mail's database read-only
  and only read message files. They work with Mail closed.
- **No send, no delete.** There are no commands for either. Drafts and
  replies are saved to Drafts for you to review and send yourself.
- **Writes are previewable.** Every write tool takes `-n`/`--dry-run`.
  `mail-mv` lists what it will move and asks first; without a terminal it
  refuses unless given `--yes`.
- **One account at a time.** Every command works within a single account
  and drops message IDs from any other, so a stray ID cannot touch other
  mail.
- **Some mail can be hidden.** Subjects listed in the config file keep
  messages out of every command (see [Hidden messages](#hidden-messages)).

## Usage

```bash
# Every mailbox, with total and unread counts
mail-folders

# The 20 newest messages in the Inbox
mail-ls

# Unread mail from one sender since a date, in a nested mailbox
mail-ls -m 'Projects/Big Deal' --from alerts@ --since 2026-11-01 --unread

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
one JSON object per line with more fields, including the RFC `Message-ID`
and the `to` and `cc` addresses as lists.

`mail-fetch` writes `<ID>.eml` and prints each path it wrote. With
`--attachments` it also extracts them into `<output-dir>/<ID>/`. If Mail has
not downloaded a message, `mail-fetch` reports it on stderr and exits with
status 1. If only part of a message is missing, it warns and writes the rest.

### Reading mail

```bash
# One message as Markdown on stdout
mail-show 388046

# A week of mail as one file per message, without quoted history
mail-ls --since 2026-11-09 -n 0 | mail-show - -q -o vacation
```

`mail-show` prints the headers as YAML frontmatter, the body as text inside
a `~~~~text` fence, and a list of attachments. The body is the plain-text
part, or the HTML part reduced to text. `-q`/`--trim-quotes` leaves out
quoted replies and the earlier messages below them, noting how many lines
went; it is a heuristic, so leave it off when the history matters.

### Changing mail

```bash
# Flag red; pick a colour; remove the flag
mail-flag 388046
mail-flag --color blue 388046
mail-flag --clear 388046

# Mark read or unread without touching the flag
mail-flag --read 388046 388045

# See what a move would do, then do it
mail-mv -n -t 'Projects/Big Deal' 388046 388045
mail-mv -t 'Projects/Big Deal' 388046 388045

# File everything from one sender, without the question
mail-ls --from alerts@ -n 0 | mail-mv --yes -t 'Projects/Alerts' -

# Show a message in Mail
mail-open 388046

# Save a draft; a .html body, or --html, makes it an HTML message
mail-draft -s 'Vacation summary' --to someone@example.org \
    --attach numbers.tsv summary.html
echo 'Short note.' | mail-draft -s 'Note' --to someone@example.org

# Save a reply above the signature and a quote of the original
echo 'Done; see the ticket.' | mail-reply 388046
mail-reply --all --no-quote 388046 reply.txt
```

`mail-mv` lists the messages on stderr and asks before moving them. Without
a terminal to ask on, it refuses unless given `--yes`. **A moved message
gets a new ID**; its `Message-ID` stays the same, so use that to refer to a
message across a move. `-p`/`--print-ids` prints the new IDs on stdout, one
per line in the order given, ready to pipe into the next tool.

`mail-draft` saves into the account's Drafts mailbox and never sends. Mail
adds your signature. A compose window appears briefly while it works.

`mail-reply` saves a reply draft the same way. Mail sets the recipients,
subject and threading headers; `--all` replies to all. The draft is the
text, your signature, then the original quoted with `>`, built from the
plain-text body because Mail drops its own quote when a script writes the
reply. It takes several seconds.

Every write tool takes `-n`/`--dry-run`.

### Account

Every command works in one account: the one named by `--account` (a name
or UUID), else by `$APPLE_MAIL_TOOLS_ACCOUNT`, else the only account on a
mail server. Mailboxes kept "On My Mac" do not count. With several
accounts and none named, the command stops and lists them.

### Hidden messages

To keep some mail out of reach, such as messages marked for encryption,
list subject patterns in `~/.config/apple-mail-tools/config.toml`:

```toml
hide_subjects = ["[secure]"]
```

A message whose subject (with any `Re:` or `Fwd:`) contains a pattern,
ignoring case, is treated by every command as if it did not exist:
`mail-ls` leaves it out, and the commands that take IDs, writes
included, report `No message with ID 6, or it is hidden` (or `with
Message-ID ...`). Patterns are plain substrings without leading or
trailing spaces, not regular expressions. Case is ignored for ASCII
letters only.

Deliberately, no option or environment variable turns this off; edit the
file. A config file that cannot be read, or holds an unknown setting, is
an error for every command rather than hiding nothing.

This is a filter on subjects, not a guarantee. It misses a reply whose
sender removed the tag, earlier messages in the same thread, and a hidden
message forwarded as an attachment. `mail-folders` counts still include
hidden messages.

## Account types and limitations

- **Verified on Exchange.** Every tool, read and write, has been used on
  an Exchange account.
- **IMAP and iCloud** are expected to work but are not yet verified. The
  reads are safe to try regardless. For the writes, start with
  `--dry-run` and `mail-mv`'s preview, on messages you can afford to
  lose track of.
- **Gmail label mailboxes** are not supported: their messages live in
  `[Gmail]/All Mail`, and the tools refuse to list a label.
- **macOS only.** The tools read Mail's private store layout (currently
  `~/Library/Mail/V10`), which Apple may change in a new macOS release.
- A message Mail has not downloaded cannot be read; `mail-fetch` and
  `mail-show` say so.

## Composing with other tools

Each command does one thing, prints TSV with the message ID in column 1,
and accepts `-` to read IDs from stdin, so they chain with each other and
with ordinary Unix tools:

```bash
# Read today's unread mail from every mailbox, without quoted history
mail-ls -A --unread --since "$(date +%F)" -n 0 | mail-show - -q

# Subjects only, for a quick scan
mail-ls -A --unread -n 0 | cut -f 6
```

The same properties suit scripts and AI assistants. An assistant can
read mail cheaply with `mail-ls` and `mail-show`, and can be allowed to
run them freely while the write tools stay behind an approval step.
`mail-help TOOL` exists for that split: it prints a write tool's
`--help` without running it, so it can be allowed even where the tool
itself is not.

A typical workflow pairs this with another system's command-line tools,
such as a ticket tracker's: list the notification mail for a ticket with
`mail-ls --subject`, read it with `mail-show`, act on the ticket with the
tracker's own CLI, then file the mail with `mail-mv -p`, which prints the
moved messages' new IDs for the next step.

## Python API

```python
from apple_mail_tools import MailStore, load_eml

with MailStore() as store:
    inbox = store.mailbox(store.account(), "Inbox")  # or account("Work")
    for message in store.messages(inbox, unread=True, limit=5):
        print(message.id, message.sender, message.subject)
        eml = load_eml(store, message)  # complete RFC 822 bytes
```

## Tests

```bash
uv run pytest                     # unit tests
uv run pytest --run-integration   # also read the real Mail store
```
