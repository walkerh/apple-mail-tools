# mail-tools plan

Small Unix-style tools for Apple Mail.
`CLAUDE.md` describes what exists; this file tracks what is left.

## Read side

- [x] `mail-folders`: accounts and nested mailbox paths with counts
- [x] `mail-ls`: list messages by mailbox, date, sender, subject, state
- [x] `mail-fetch`: write `.eml`, reassemble `.partial.emlx`, extract
      attachments
- [x] Accept a row ID or an RFC `Message-ID`
- [x] Fixture store for unit tests; integration tests behind
      `--run-integration`
- [ ] A rendered text/Markdown form of a message (like rt-tools'
      `ticket.md`) as a separate tool, for cheap bulk reading

## Write side

Writes go through AppleScript/JXA via `osascript`, using the database to
find the message's mailbox first. They need Automation permission for the
terminal to control Mail, and Mail must be running.

- [ ] Time a `whose id is N` lookup in the Exchange Inbox
- [ ] Explain the Gmail lookup failure (below); Gmail stays read-only until
      then
- [ ] `mail-mv -t DEST ID...`: `--dry-run`, plus a preview and confirmation
      prompt with `--yes` to skip it
- [ ] `mail-flag ID...`: set/clear flag and colour; `--read` / `--unread`
- [ ] `mail-draft`: create a draft from text or HTML, `--attach`; never
      sends
- [ ] `mail-open ID`: open the message in Mail via a `message://` URL

No send and no delete commands.

### Findings so far (probe of 2026-11-16)

- **Row ID equals AppleScript `id` on Exchange.** In a 43-message nested
  Exchange folder,
  `first message of mailbox "A/B/C" of account id "<uuid>" whose id is N`
  returned the matching `Message-ID` in 0.63 s. Slash-separated nested
  mailbox names and `account id "<uuid>"` both work.
- **Gmail lookup failed.** The same lookup for the newest message in
  `[Gmail]/All Mail` (96,687 messages) found the mailbox but not the
  message ("Invalid index", -1719). Cause unknown. Gmail messages are stored
  in All Mail and attached to label mailboxes through the `labels` table,
  so the lookup may need to go through a label mailbox instead.
- **Lookup cost scales with mailbox size.** That failed lookup took 14.5 s,
  so `whose id is N` looks like a linear scan. The Exchange Inbox has not
  been timed.
- **Untested**: an actual move or flag, and HTML drafts (Mail's scripting
  support for HTML content is historically unreliable).
