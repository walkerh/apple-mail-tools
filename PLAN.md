# mail-tools plan

Small Unix-style tools for Apple Mail.
`CLAUDE.md` describes what exists, including what was learned about
scripting Mail; this file tracks what is left.

## Read side

- [x] `mail-folders`: nested mailbox paths with counts
- [x] `mail-ls`: list messages by mailbox, date, sender, subject, state
- [x] `mail-fetch`: write `.eml`, reassemble `.partial.emlx`, extract
      attachments
- [x] Accept a row ID or an RFC `Message-ID`
- [x] Exchange only: every tool defaults to it; label mailboxes refused
- [x] Fixture store for unit tests; integration tests behind
      `--run-integration`
- [ ] A rendered text/Markdown form of a message (like rt-tools'
      `ticket.md`) as a separate tool, for cheap bulk reading

## Write side

- [x] Time a `whose id is N` lookup in the Exchange Inbox (0.3 s)
- [x] `mail-flag ID...`: set/clear flag and colour; `--read` / `--unread`
- [x] `mail-mv -t DEST ID...`: `--dry-run`, plus a preview and confirmation
      prompt with `--yes` to skip it
- [x] `mail-open ID`: open the message in Mail via a `message://` URL
- [x] `mail-draft`: create a draft from text or HTML, `--attach`; never
      sends

No send and no delete commands.

## Open questions

- [ ] `mail-mv` prints nothing on success, and the moved messages have new
      row IDs. Decide whether it should report them (it would have to wait
      for the database and match on `Message-ID`).
- [ ] `mail-draft` cannot reply to a message. A `--reply-to ID` that sets
      the subject, recipients and threading headers would need a different
      AppleScript route (`reply m`).
- [ ] The HTML that `mail-draft` saves is wrapped by Mail in a styled
      `<blockquote>`. Check how it renders for recipients in Outlook.
