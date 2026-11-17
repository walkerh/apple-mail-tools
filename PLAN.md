# apple-mail-tools plan

Small Unix-style tools for Apple Mail.
`CLAUDE.md` describes what exists, including what was learned about
scripting Mail; this file tracks what is left.

## Where things stand (2026-11-16)

Everything checked below is committed on `claude` and was verified against
real Mail, including `mail-mv --print-ids` (Inbox → Archive → Inbox).

Next:

1. `mail-reply` (write side, below)
2. Attachment extraction as its own primitive (read side, below)

For testing the write tools, use only messages the user has set aside
for it. Their row IDs change with every move.

## Read side

- [x] `mail-folders`: nested mailbox paths with counts
- [x] `mail-ls`: list messages by mailbox, date, sender, subject, state
- [x] `mail-fetch`: write `.eml`, reassemble `.partial.emlx`, extract
      attachments
- [x] Accept a row ID or an RFC `Message-ID`
- [x] Exchange only: every tool defaults to it; label mailboxes refused
- [x] Fixture store for unit tests; integration tests behind
      `--run-integration`
- [x] `mail-show`: a message as Markdown (frontmatter, fenced body text,
      attachment list), for cheap bulk reading; `--trim-quotes`
- [ ] Attachment extraction as its own primitive. `mail-fetch
      --attachments` already extracts them beside the `.eml`; decide what
      the dedicated tool adds (no `.eml`, selection by name, conversion of
      spreadsheets to TSV as rt-tools does) and link the files from
      `mail-show`

## Write side

- [x] Time a `whose id is N` lookup in the Exchange Inbox (0.3 s)
- [x] `mail-flag ID...`: set/clear flag and colour; `--read` / `--unread`
- [x] `mail-mv -t DEST ID...`: `--dry-run`, plus a preview and confirmation
      prompt with `--yes` to skip it
- [x] `mail-open ID`: open the message in Mail via a `message://` URL
- [x] `mail-draft`: create a draft from text or HTML, `--attach`; never
      sends
- [x] `mail-mv -p/--print-ids`: print the new ID of each moved message
- [ ] `mail-reply ID`: a reply draft as its own primitive, mirroring
      rt-tools' `reply-ticket`. Needs AppleScript's `reply m` (untested) so
      that Mail sets the recipients, subject and threading headers. Saves a
      draft; never sends. Start by probing `reply m`: whether
      `opening window` is needed, how to put text above the quoted
      original, whether `close window 1 saving yes` saves it as it does for
      `mail-draft`, and reply-all.

No send and no delete commands.

## Later

- [ ] The HTML that `mail-draft` saves is wrapped by Mail in a styled
      `<blockquote>`. Check how it renders for recipients in Outlook.
