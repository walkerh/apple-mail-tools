# apple-mail-tools roadmap

`CLAUDE.md` describes what exists, including what was learned about
scripting Mail; this file tracks what is left. Everything else listed in
the README is built and verified on an Exchange account.

## Other account types

- [ ] Probe an iCloud/IMAP account read-only: account name, mailbox URL
      scheme and paths, `.mbox` layout, `.partial.emlx` and attachment
      layout, Drafts mailbox name
- [ ] Run the integration tests with `APPLE_MAIL_TOOLS_ACCOUNT` set to
      that account
- [ ] Confirm that the Envelope Index row ID is the AppleScript `id` of a
      message there too (`actions.py` relies on it)
- [ ] Verify `mail-flag`, `mail-mv --print-ids`, `mail-draft` and
      `mail-reply` on test messages, then list the account type as
      verified in the README

## Read side

- [ ] Attachment extraction as its own primitive. `mail-fetch
      --attachments` already extracts them beside the `.eml`; decide what
      a dedicated tool adds (no `.eml`, selection by name, conversion of
      spreadsheets to TSV) and link the files from `mail-show`

## Write side

- [ ] Try `mail-reply --all` on a test message with Cc recipients
- [ ] The HTML that `mail-draft` saves is wrapped by Mail in a styled
      `<blockquote>`. Check how it renders for recipients in Outlook.

No send and no delete commands.
