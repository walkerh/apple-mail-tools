# Notes for reviewers

## Review scope

Notes for automated reviewers of this branch's subject. They exist to
keep reviews on target and to stop settled findings from coming back.

### Scope

- AUDIENCE AND PURPOSE: `hide_subjects` is a fail-closed filter in a
  single-user CLI toolkit. It keeps messages with tagged subjects (e.g.
  `[secure]`) out of reach of every tool, including an AI assistant
  that drives the tools.
- BAR: report any path through the `mail-*` commands that lists, shows,
  resolves or writes a hidden message; config handling that could
  silently hide nothing; and docs that do not match the code. Do not
  report style nits in tests.
- OUT OF SCOPE: bypasses outside the commands: the Python API
  (`MailStore` attributes, `emlx` and `actions` functions, hand-built
  `Message` objects), reading the Envelope Index or `.emlx` files, or
  running `osascript` directly. **Why:** the filter hardens the CLI
  only. A caller that can import the API can as easily open the
  database, so hardening the API buys nothing.
- OUT OF SCOPE: thread leakage (quoted text in other messages, replies
  whose tag was removed, a hidden message forwarded as an attachment).
  **Why:** a subject filter cannot catch these; the README states them
  as known gaps.
- OUT OF SCOPE: Unicode case folding, normalization and look-alike
  characters. **Why:** the README says case is ignored for ASCII only.
- OUT OF SCOPE: hardening of `config.toml` (permissions, ownership,
  symlinks, who may edit it). **Why:** whoever can edit the file is the
  user the filter serves.

### Settled
