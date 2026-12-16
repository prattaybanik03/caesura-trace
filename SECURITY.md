# Security policy

## Reporting a vulnerability

Please report security problems privately, through this repository's
**Security** tab: choose **Report a vulnerability**. Do not open a public
issue for them.

Examples of what to report:

- an identifier the scanner should find that passes through `redact` unchanged;
- an original value appearing in a receipt, an error message or other output
  that should hold none;
- any network access by the tool;
- a way to make `rehydrate` restore values into the wrong text.

Describe the problem with made-up values. Never send a real tax file number,
Medicare number or other real identifier, or a file that holds one.

## Supported versions

Caesura Trace 0.1 is feature-complete. Security and compatibility fixes are
released as 0.1.x patch versions. Only the latest 0.1.x release receives them.
