# Changelog

All notable changes to Caesura Trace are listed here. Versions follow
[semantic versioning](https://semver.org/).

## 0.1.0 (unreleased)

The first release. It works offline after installation, and the package holds
no network code.

### Finds

- Australian tax file numbers (TFN), ABNs, ACNs, Medicare card numbers and
  IHIs, each checked against its checksum.
- DVA file numbers, BSBs, NDIS numbers and dates of birth beside their labels.
- Australian mobile and landline numbers and email addresses.
- Names, passport numbers and driver licence numbers where the document labels
  them.
- Values that repeat one already found, and digits, dashes and spaces written
  in other Unicode forms.

It does not look for names in free text, street addresses or other details.
The README lists what it finds and what it misses.

### Commands

- `scan` reports each finding's position and kind, never its value, for a file
  or a whole folder.
- `redact` replaces findings with reversible tokens and saves the original
  values in a separate local map.
- `rehydrate` puts the values back, also into an AI assistant's reply that
  kept the tokens or changed only their letter case or Markdown escapes.
- `verify-receipt` checks the hash chain of the receipt that each command
  writes, with counts and rule versions and no values.
- `demo` writes a seeded synthetic sample, and `bench` scores the synthetic
  benchmark dataset.
- `ui` opens a desktop window for the same steps: open, paste, redact, copy,
  restore a reply, save and scan a folder.

### Desktop app

- A tagged release builds a desktop app for Windows and macOS that needs no
  Python, with a `SHA256SUMS.txt` file of checksums and build attestations.
