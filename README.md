# Caesura Trace

Caesura Trace is an open-source tool for finding and redacting Australian
identifiers and labelled names in text. It runs offline on your computer,
in a desktop window or from the command line.

An AI assistant can help you draft a reply to a letter. It probably
doesn't need the tax file number at the top.

Trace replaces the identifiers it finds with tokens. You review the text,
choose what to share, then bring the draft back to Trace to restore the
values where the tokens appear.

## Product demo

[![Trace highlights identifiers in a sample letter, replaces them with tokens and restores an email address and a business number in the reply.](bench/media/walkthrough.gif)](bench/media/demo.mp4)

*[Watch the captioned demo (MP4, 24 seconds)](bench/media/demo.mp4) ·
[See the redacted letter](bench/media/redact.png) ·
[See the restored reply](bench/media/restore.png)*

Watch the email address and business number change into tokens in the
letter. The simulated reply contains those same tokens. Pressing
**Restore reply** puts both values back. The letter is synthetic and the
demo makes no call to an AI service.

[Try the sample](#install) · [How it works](#architecture) ·
[Benchmark](#benchmark) · [Detection limits](#what-it-finds-and-what-it-misses)

## At a glance

| Question | Answer |
| --- | --- |
| What does it find? | Australian identifiers such as TFNs, Medicare card numbers and ABNs, email addresses, Australian phone numbers and names in labelled fields. [Full list and matching rules](#what-it-finds-and-what-it-misses) |
| What can it miss? | A name in a sentence, a street address or a number written in an unsupported format can pass through unchanged. Read the redacted text before sharing it. |
| Where do the originals go? | The [desktop window](#in-the-window) keeps the map in memory unless you save it. The [command line](#with-the-command-line) writes it to a file. Keep the map private. |
| Can I just check files? | [Scan a folder](#scan-a-folder) to see where each match occurs. The command line records totals in a receipt by default. |
| How well does it work? | [Compare Trace with a simple regex scanner](#benchmark). The synthetic cases were developed alongside the rules, so the results favour Trace. |

## Background and the question

Suppose a letter asks you to correct an invoice. One Australian business
number (ABN) belongs to the supplier and another to the customer. If you
replace both with the word *redacted*, how can a draft reply tell you
which ABN to change?

The question behind Trace is whether a draft can keep those references
distinct while the original numbers stay on your computer.

There is a second problem. A string of digits might be a tax file number
or an order reference. Redacting every plausible number can remove the
very reference someone needs to answer the letter. That is why we tested
Trace on ordinary references as well as identifiers.

## What we built

The [desktop window](#desktop-window) lets you compare the original and
redacted text side by side. The [command line](#with-the-command-line)
supports the same round trip with files. You can also
[scan a folder](#scan-a-folder) to locate matches before deciding what to redact.

### Architecture

~~~mermaid
flowchart TD
    subgraph Core[On your computer]
        UI[Desktop window] --> S
        CLI[Command line] --> S
        S[Scan text] -->|Matches| R[Replace with tokens]
        R --> T[Redacted text]
        R --> M[Private token map]
        M --> H[Restore tokens]
        H --> O[Restored reply]
        T --> V[Review the redacted text]
    end
    V -.->|You paste text| A[Optional external AI assistant]
    A -.->|You bring back the reply| H
~~~

The dotted arrows are steps you take. Trace has no connection to the
assistant. Anything the scanner misses stays in the text you review.

- [Scanning](src/caesura_trace/core/scan.py) uses [Australian rules](src/caesura_trace/packs/au.py)
  and [common rules](src/caesura_trace/packs/common.py). It checks formats,
  nearby labels and check digits where applicable, then resolves overlapping
  matches. A scan can stop here.
- [Redaction and restoration](src/caesura_trace/core/redact.py) share a map.
  Within one redaction, the same exact text matched as the same kind gets
  the same token each time. Two different ABNs get different tokens. The
  map holds the originals, so keep it private.
- [Receipts](src/caesura_trace/core/receipt.py) record counts by kind and the
  rule version. They link each entry to the previous one by hash. A receipt
  cannot restore a reply. [What receipt verification can detect](#more-commands).

### How we tested it

We compared Trace with a simple regex scanner on the kinds each supports.
Only Trace had a rule for names. A match had to identify both the right
kind of identifier and its exact start and end in the text.
We also checked how often each scanner flagged a document that contained
no target identifiers.

On the [synthetic benchmark](#benchmark), Trace found a larger share of
the target identifiers and flagged fewer documents that had none. The
regex scanner was faster.
The examples were written alongside the rules, so the open question is how
well those results carry over to documents from other sources.

## Install

### With Python

Use Python 3.12 or later. To try Trace on the demo letter, install from
source and open the desktop window.

The desktop window uses Tk. Python from python.org and the Python that uv
installs include it. With Homebrew's Python, install `python-tk` too. On
Linux, install the system Tk package first, for example `python3-tk` on Debian
and Ubuntu or `python3-tkinter` on Fedora.

~~~sh
git clone https://github.com/prattaybanik03/caesura-trace.git
cd caesura-trace
python -m pip install .
caesura-trace --version
caesura-trace ui
~~~

The sample opens with the findings highlighted. Press **Redact** and
compare the two panes. Find the token that replaced the email address,
paste it into the reply pane and press **Restore reply**. The address
should reappear in the restored reply.

[Use your own document](#in-the-window) ·
[Try the command line](#with-the-command-line) ·
[Explore the desktop controls](#desktop-window)

<a id="desktop-app-for-windows-and-macos"></a>

<details>
<summary>Windows and macOS standalone builds (when available)</summary>

When a standalone build is available on the
[Releases page](https://github.com/prattaybanik03/caesura-trace/releases),
you can use it without installing Python. Download the file for your computer
and the accompanying `SHA256SUMS.txt`.

- Windows (64-bit): `caesura-trace-windows-x64.exe`
- macOS on Apple silicon (M1 or later): `caesura-trace-macos-arm64.zip`
- macOS on Intel: `caesura-trace-macos-x64.zip`

Before you open it, check that the download is the file the release built.
Work out its checksum and compare it with the line for that file in
`SHA256SUMS.txt`; they must be the same, ignoring letter case:

- Windows, in PowerShell: `Get-FileHash caesura-trace-windows-x64.exe`
- macOS, in Terminal: `shasum -a 256 caesura-trace-macos-arm64.zip`

If you have the GitHub command line tool, you can also check the build
attestation, which shows the file was built by this repository's release
workflow:

~~~sh
gh attestation verify caesura-trace-windows-x64.exe --repo prattaybanik03/caesura-trace
~~~

The apps are not code-signed, so the first time you open one, the system warns
you:

- Windows: double-click the `.exe`. If a blue "Windows protected your PC"
  window appears, choose "More info", then "Run anyway".
- macOS: double-click the `.zip` to unpack it, then double-click Caesura
  Trace. If macOS says it cannot check the app, choose "Done". Open System
  Settings, choose Privacy & Security, scroll down to Security, and choose
  "Open Anyway" beside the message about Caesura Trace. Confirm with your
  password, then choose "Open Anyway" again.

A work computer managed by an IT team may block apps that are not signed; ask
them, or install with Python as above. Antivirus software can wrongly flag a
new unsigned app: check the checksum, and report it to your antivirus vendor
as a false positive if you trust the download.

</details>

## Ask an AI about a document with the identifiers Trace finds replaced by tokens

A token like `[AU_TFN_1_K7QW2M]` stands for a tax file number. The map
connects that token to the original number. Keep the map until you have
restored the reply. Anyone with the map can read the original values.

Trace removes the identifier kinds it knows, listed under
[What it finds and what it misses](#what-it-finds-and-what-it-misses), and
names only where the text labels them. It does not remove names in free text,
street addresses or any other detail, and it can miss an identifier written in
a form it does not support. Redacted text is not automatically safe to share:
read it before you paste it anywhere.

### In the window

~~~sh
caesura-trace ui
~~~

1. Press **Paste** to use the text on the clipboard, or **Open file…** to open
   a UTF-8 text file. You can also type or paste into the original pane.
2. Press **Redact**. The redacted text appears beside the original. Read it.
3. Press **Copy redacted** and paste the text into the assistant with your
   question. The values Trace found are tokens in it; anything Trace did not
   find stays as written.
4. Copy the assistant's answer, paste it into the reply pane and press
   **Restore reply**. The status line says how many tokens were restored.
5. Press **Copy restored**. The clipboard now holds the answer with the
   original values back in place. Clipboard history and clipboard sync tools
   can keep a copy of it; if you use one, clear it when you are done.

In this synthetic example, the reply on the left contains two tokens.
**Restore reply** uses the local map to put the email address and business
number back on the right. Treat the restored text as sensitive.

![The lower panes show a tokenised reply and the restored synthetic values.](bench/media/restore.png)

The window keeps the map of its last redaction in memory and writes nothing to
disk in these steps. If the answer may come after you close the window, press
**Save redacted…** first: it saves the redacted text and its map, and
**Restore reply** asks for that map file when the window has none in memory.
If you close the window while a map exists only in memory, it asks first.

### With the command line

To try it on synthetic data, write the seeded sample, which holds a TFN and
five other identifiers:

~~~sh
caesura-trace demo --out letter.txt
~~~

Redact the document:

~~~sh
caesura-trace redact letter.txt --out redacted.txt --map local-map.json
~~~

Paste the contents of `redacted.txt` into the assistant with your question,
and save its answer as `reply.txt`. Then put the values back:

~~~sh
caesura-trace rehydrate reply.txt --out answer.txt --map local-map.json
~~~

`answer.txt` is the answer with the original values in place of the tokens.
`rehydrate` says what it did, for example:

~~~text
restored 3 tokens (2 written differently by the reply); 1 token-like text was not restored; check it by hand
~~~

`local-map.json` holds the original values: keep it on your machine and delete
it when you are done. Neither command replaces an existing output file unless
you add `--force`. Each adds an entry with counts, not values, to the receipt
`caesura_audit.jsonl` unless you add `--no-receipt`. The input can also be
`-`, for standard input.

### If the assistant changes a token

Ask the assistant to keep every token exactly as written, for example: "Keep
tokens such as [AU_TFN_1_K7QW2M] exactly as written." If it does not:

- A token written in another letter case, such as `[au_tfn_1_k7qw2m]`, or with
  Markdown backslash escapes, such as `\[AU\_TFN\_1\_K7QW2M\]`, is still
  restored. The summary counts it as written differently.
- A token changed in any other way, such as `AU_TFN_1_K7QW2M]` with a bracket
  missing or `[AU TFN 1 K7QW2M]` with spaces, is left as written and counted as
  not restored. Find it in the reply, fix it, and restore again (with
  `--force` on the command line, to replace `answer.txt`).
- A token with a number the map does not hold, such as `[AU_TFN_2_K7QW2M]`,
  is left as written and counted as not in the map.
- A reply that holds a token from another redaction is refused, and nothing is
  written.

`redact` refuses a file that already holds a token, as written or in either of
the forms above, and names its line, since its reply could not be restored.

The six characters at the end of each token are drawn fresh for every
redaction, so yours will differ from these examples. A map restores only
tokens with its own ending.

## Scan a folder

~~~sh
caesura-trace scan my-folder
~~~

`my-folder` stands for a folder of your own: give its path, or `.` for the
folder you are in. `scan` takes a folder as well as a file. It lists the whole folder first, then
reads every UTF-8 text file under it, whatever its extension, in sorted order.
It prints one line per finding as `relative/path:line:col KIND`, with no
values. Each file's lines are printed as soon as that file is scanned:

~~~text
letter.txt:2:6 AU_TFN
letter.txt:3:6 AU_ABN
letter.txt:4:6 AU_ACN
letter.txt:5:11 AU_MEDICARE
letter.txt:6:6 AU_IHI
letter.txt:7:8 EMAIL
~~~

A summary on stderr counts the files scanned, the files with findings and the
skips by reason:

~~~text
2 files scanned, 1 with findings, 2 skipped (version control folders: 1, not UTF-8 text: 1)
~~~

It skips, and counts by reason:

- `link`: symbolic links and junctions, files or folders. They are not
  followed, so the scan stays inside the folder you chose.
- `version_control`: `.git`, `.hg` and `.svn` folders, which hold a version
  history rather than your documents.
- `not_text`: files with a NUL byte or that are not valid UTF-8. Word
  documents and PDFs are usually skipped for this reason: save them as text to
  scan them.
- `too_large`: files over 16 MiB, the most `redact` takes.
- `trace_file`: Trace's own files. Token maps hold the original values, and
  receipts (`caesura_audit.jsonl` and the one in use) and `.caesura-` staging
  files are not documents.
- `unreadable`: files and folders it cannot read. The scan carries on without
  them.

A file whose relative path holds an identifier, such as an email address in
its name, is shown as `file N (its name holds an EMAIL)`, so the output does
not repeat the value. A name carries no label, so a number in it is also
checked on its own: digits, with at most one space, hyphen, dot or underscore
between two of them, that pass the same TFN (9 or 8 digits), ABN, ACN,
Medicare or IHI check the scanner uses are shown as
`file N (its name may hold an AU_TFN)`, naming each kind whose check passed.
The name is read as text is: digits from other scripts as 0 to 9, Unicode
dashes and spaces as ASCII ones, and invisible characters both ways. Numbers
that pass none of these checks, such as dates and version numbers, are shown
as they are. The 8-digit TFN check is weak, so some dates in names are
masked too, whether run together (`yyyymmdd`, `ddmmyyyy`) or written with
hyphens (`yyyy-mm-dd`), as are some 8-digit counters.

N counts every entry the scan reports, skipped ones included, in the order of
the walk: names in each folder sorted by character code, and a folder's
contents at that folder's place. A skipped `.git` folder or link counts as one
entry. A folder the scan goes into is not counted itself.

A folder that holds more than 100,000 files is refused before any file is
read, with "folder holds more than 100,000 files; scan a smaller folder". The
limit counts folders as well as files. The command exits with code 2 and
writes no receipt.

With `--format json`, `scan` prints one JSON object, written file by file as
the scan goes:

- `files`: every file scanned, each with its `path`, its `findings` (kind,
  position, line and column, never the value) and its `counts` by kind;
- `skipped`: each file or folder not scanned, with its `path` and its `reason`;
- `counts`: the totals by kind over every file;
- `policy_version`: the versions of the rules used.

The receipt gets one entry for the whole scan, with the total counts and no
file names. `redact` and `rehydrate` take one file at a time: given a folder,
they write nothing and exit with code 2.

## More commands

~~~sh
caesura-trace demo --out sample.txt
caesura-trace scan sample.txt --format json
caesura-trace redact sample.txt --out redacted.txt --map local-map.json
caesura-trace rehydrate redacted.txt --out restored.txt --map local-map.json
caesura-trace verify-receipt caesura_audit.jsonl
~~~

When `scan` finds a name, in a file or a folder, it adds a note on standard
error that names are found only where the text labels them.

The offline demo creates a seeded synthetic sample. This separate example is the
redacted output from the first case in the synthetic benchmark dataset, using
`caesura-trace redact case.txt --out redacted.txt --map local-map.json --no-receipt`:

~~~text
Referral [wexnu] | NDIS: [AU_NDIS_1_XM3SZT] | DOB: [DOB_1_XM3SZT] | DVA: [AU_DVA_1_XM3SZT]
~~~

`rehydrate` refuses a file from another redaction and writes nothing.

Review redacted text before sharing it. Scanner rules cover supported identifier
forms and can miss others. The local map holds the original values. Keep it on
your machine and delete it when done. Use one writer per receipt file.
Choose distinct local filenames for the input, output, map and receipt. Names
that differ only in case or Unicode normalization are treated as the same.

Receipt verification finds an entry that was changed, or removed from the
middle of the chain. It does not detect the most recent entries being deleted,
the file being emptied, or the whole chain being rewritten with new hashes:
each of these still verifies as intact. To catch them, keep a copy of the last
entry's hash where the receipt's writer cannot change it, and compare.

## Desktop window

![The built-in synthetic sample on the left and its redacted text on the right.](bench/media/redact.png)

~~~sh
caesura-trace ui
~~~

This opens a window on your machine. It starts on the built-in synthetic
sample, already scanned, with each finding highlighted and its kind written
beside it. From there:

- **Open file…** (Ctrl+O) opens a UTF-8 text file of up to 16 MiB.
- **Scan folder…** scans every text file in a folder, with the same rules and
  skips as `caesura-trace scan` on a folder. The status line shows its
  progress, and **Cancel scan** stops it between files. A large file keeps
  the window busy until it has been scanned. When it is done, a list shows each
  file with findings and its counts by kind, and the status line gives the
  skips by reason and, when the scan found a name, notes that names are found
  only where the text labels them. A name that holds an identifier, or may hold one, is shown
  as `file N` as described in [Scan a folder](#scan-a-folder). Choose a file in
  the list to open it.
- **Show sample** goes back to the built-in synthetic sample.
- **Paste** replaces the text with the clipboard's. You can also type in the
  original pane, or paste at the cursor with Ctrl+V. Findings are highlighted
  again when you pause typing, and any earlier redaction is cleared so the
  redacted text always matches the text on screen.
- **Redact** (Ctrl+R) shows the redacted text beside the original.
- **Copy redacted** puts the redacted text on the clipboard. It holds tokens in
  place of the values Trace found. Read it before you paste it: anything Trace
  did not find stays as written.
- **Save redacted…** (Ctrl+S) saves the redacted text and its map together.
  You choose where the map goes. It holds the original values: keep it on your
  machine and delete it when done.
- **Restore…** (Ctrl+Shift+R) opens a redacted file and its map, shows the
  restored text and offers to save it.
- **Restore reply** and **Copy restored** put the values back into an AI
  assistant's answer, as described in
  [Ask an AI about a document with the identifiers Trace finds replaced by tokens](#ask-an-ai-about-a-document-with-the-identifiers-trace-finds-replaced-by-tokens).
  The status line says how many tokens were restored, how many the reply wrote
  differently, and how many token-like texts were left for you to check.
  **Copy restored** puts the original values on the clipboard, where clipboard
  history or sync tools can keep them: clear them when you are done.

Text over 16 MiB is refused. The window asks before replacing an existing file
and does not display the map's contents: it refuses to open or paste a map as
text. Each save adds a receipt entry to `caesura_audit.jsonl` in the folder of
the saved output; viewing the sample, scanning a folder, copying and restoring
a reply write nothing. Like the commands, the window works offline. Very large
files, several MiB of dense identifiers, can take a while to scan and show in
the window.

The window uses Tk from Python's standard library. On Linux, install the system
Tk package first, for example `python3-tk`. Without Tk, `caesura-trace ui` says
so and exits.

## What it finds and what it misses

It looks for Australian tax file numbers (TFN), ABNs, ACNs, Medicare card
numbers (with or without the reference number), IHIs, DVA file numbers, BSBs,
NDIS numbers, Australian mobile and landline numbers, email addresses and
dates of birth, and for names, passport numbers and driver licence numbers
where the document labels them. It does not look for names in free text,
street addresses, ARBNs, 13, 1300, 1800 or 1900 numbers, or anything else.

How it decides:

- TFNs, ABNs, ACNs, Medicare numbers and IHIs must pass their checksums.
  Supported groups separated by spaces or no-break spaces can match without
  a label. TFNs, ABNs and ACNs also support hyphens between groups.
  A TFN, ABN, ACN or Medicare number written as one run of digits needs a label
  unless it matches a value already identified in the document. A Medicare
  number's tenth digit, its issue number, must be 1 to 9; the reference
  number after it may be any digit.
- An older 8-digit TFN, run together or grouped 3-3-2 with spaces or hyphens,
  always needs a label unless it matches a value already identified in the
  document. Its check uses weights given by secondary sources, not a
  published ATO specification. Eight digits followed by a hyphen and any
  digit, or by a space and a group of one to three digits, or of four digits
  that is not a year from 1900 to 2099, are not read as one, so a longer
  value written 3-3-2-2, 3-3-2-4, 8-2 or with hyphens between all its
  groups is not masked. A 9-digit value written 3-3-2-1 or 8-1 is read
  whole as a 9-digit TFN if it passes the 9-digit check, and also needs a
  label; if it fails, none of it is masked. A separate year, date or time
  after the eight digits and a space does not stop them being read. So a
  longer number beside a TFN label whose later group looks like a year, a
  date or a time can be masked in its first eight digits only.
- A DVA file number, BSB, NDIS number or date of birth needs an initial label.
  Phone numbers and email addresses need none.
- A phone number is a mobile number starting 04, or a landline with the area
  code 02, 03, 07 or 08. It may start 0, +61 or +61 (0), or put the area code
  in brackets, and may be run together or grouped by spaces; a mobile number
  may also be grouped by hyphens. An email address is a local part of letters,
  digits, dots and the usual symbols, an at sign and a dotted domain.
- A date of birth must be a real calendar date. It may be written d/m/yyyy,
  dd-mm-yyyy, d.m.yyyy, yyyy-mm-dd (with or without a time after it: the
  letter T, hours and minutes, then optional seconds and a Z or an offset
  such as +10:00), yyyy/mm/dd, as eight digits run together (ddmmyyyy
  or yyyymmdd), d Month yyyy, d Month, yyyy, d-Mon-yyyy or Month d, yyyy. A
  month name may be in any case and abbreviated, with or without a full
  stop, "Sept" included, and a day may have an ordinal such as "1st". The
  slash, hyphen and dot forms, and a day before a month name with no comma,
  also take a two-digit year, read as valid if the date exists in either
  the 1900s or the 2000s.
- A passport number or a driver licence number is found only beside a label,
  or where it repeats a value already found. Neither has a check digit. Their
  formats come from identity verification providers and state agency pages,
  not from a published specification. A passport number is one or two
  letters and seven digits, as one word. Its labels are passport, passport
  no, number or #, travel document number, and document number or no when
  "passport" is on the same line. A code of letters and digits in that shape
  near the word "passport", such as a booking code, can be masked as a
  passport number. A licence number and a licence card number are reported
  as one kind: 6 to 10 letters and digits holding at least 4
  digits, run together or grouped by single spaces or hyphens. A year range
  (2019-20, 2019-2024 or 2019 2024), a time range (0900-1700) and a 13 xx xx,
  1300, 1800 or 1900 number are not read as one. A licence number followed
  by a space and a date, such as an expiry date, is still read. Its labels
  are driver licence, driver license, driver's licence and drivers license,
  alone or with number, no or #, DL number, licence number, no or #, licence
  or permit number, licence card number, and card number when "licence" or
  "license" is on the same line.
  Customer reference number (CRN) is not a licence label. Keys such as
  `passportNumber`, `driver_licence_no` and `licenceCardNumber` count. Where
  a passport or licence number overlaps a value of another kind, such as a
  grouped TFN or a mobile number, the other kind names it.
- A label counts shortly before the value on the same line, alone in
  parentheses straight after it as in "(TFN)", at the end of the line directly
  above a value that starts its line, or at the head of the value's column in
  a table. Labels inside snake_case and camelCase keys such as
  `tax_file_number`, `client_tfn` or `clientTfn` count, and so do the dotted
  labels "A.B.N.", "A.C.N." and "D.O.B.". A word that only contains a label's letters,
  such as "abnormal", does not. The broad words "born", "veteran" and "gold",
  "white" or "orange card" count as words and in snake_case keys, but not
  after a change of case, so `newBorn` and `myGoldCard` are not labels.
  "Birthday" does count after a change of case, for keys such as
  `patientBirthday`, so a key such as `happyBirthday` is read as a date of
  birth label too.
- The scanner checks for repeats of identified values even without another
  label. Each copy still needs a supported format and clear boundaries. For
  example, a digit followed by a space before a grouped number can make it
  look like part of a longer number. Dates must repeat in the same spelling.
  A phone number written with +61, +61 (0), (0X) or 0X is one value when
  repeats are checked, but each written form gets its own token: the same
  number written two ways shows as two tokens in the redacted text. Copies
  written the same way share one token.
- When a value passes the rules of more than one kind, the kind whose own
  label is nearest before it names it. A copy with no label of its own takes
  the kind of the first copy found beside its label.
- Where two found values overlap, such as a TFN inside an email address, the
  mask covers every character of both, under the kind that ranks first.
- A name is found only straight after a field label and its separator
  ("Name:", "Surname -", `"firstName": "`), after "Dear" or a title (Mr, Mrs,
  Ms, Miss, Mx, Dr, Prof), or in a table column whose header is a name label.
  Labels include name, full name, patient, client, customer, member, employee
  and applicant name, given, first, middle, preferred, last and family name,
  surname, name of patient and next of kin, in any key style such as
  `last_name` or `fullName`. A name is one to five capitalised words on its
  line, with hyphens, apostrophes, accents, initials and the particles van,
  von, de, da, del, di, le, la, bin, binti, ibn, bint, al, el and ap between
  them. A particle joined by a hyphen to a capitalised word, as in al-, el-
  or ibn-, is part of that word.
  `SURNAME, Given` is read whole under a surname or full-name label.
  Placeholders and generic words such as N/A, TBC, Unknown, Not Provided,
  Withheld, Anonymous, See Attached, Sir, Madam, Hiring Manager, Valued
  Customer and All are not names, and neither is a word after "the name" in a
  sentence. A labelled name of two or more words
  is also found where it appears again, in any case; a one-word name is not.
- Digits from other scripts, such as fullwidth digits, are read as 0 to 9,
  Unicode dashes and minus signs as hyphens, Unicode spaces as spaces, and
  fullwidth plus signs, slashes and at signs as their ASCII forms. Trace checks
  lines containing invisible characters twice, once with those characters
  in place and once with them removed. These include zero-width spaces,
  joiners, soft hyphens, direction marks, variation selectors, tag characters
  and NUL. Trace maps matches back to the original text for masking.
  It can still miss a value or mask only part of it. Before sharing the
  output, compare it with the original and check that each sensitive value
  is fully masked.

Agencies and data standards write these numbers in different ways; the forms
above are the ones supported. The IHI check follows HL7 Australia's published
profile; the TFN, ACN and Medicare checks and the NDIS number's length and
prefix come from secondary sources.

What it misses or gets wrong:

- A label written after the value in any other way, as in "is my TFN", a
  label two or more lines above the value, or one followed by other words on
  the line above.
- A table column whose header names no identifier, such as "ID".
- A TFN, ABN, ACN or Medicare number written as one run of digits in a sentence
  with no label.
- Business phone numbers starting 13, 1300, 1800 or 1900, which are not looked
  for. A landline written without its area code, or with the area code in a
  separate field, and a mobile number starting 05 are not found either.
- ARBNs, which are not looked for. A grouped ARBN that passes the ACN check
  can be reported as an ACN.
- An email address with a quoted local part, as in `"first last"@example.com`,
  and one spelled out in words, as in "name at example dot com".
- A date of birth with no label, a hyphenated numeric date with a one-digit
  day or month, as in 1-2-1985, and a date that does not exist, such as
  31 February.
- Some grouped numbers that are not identifiers, such as order numbers, pass a
  checksum and are masked as a TFN or ACN. A ten-digit number that starts with
  a zero can be masked as a phone number, and a number beside a BSB label, such
  as an account number, as a BSB. Another 8-digit number beside a TFN label,
  such as a reference number, can pass the weak 8-digit check and be masked
  as a TFN.
- A 9-digit TFN beside its label written in a rarer grouping, such as 4-4-1,
  2-2-2-2-1, or 3-3-2-1 with both a space and a hyphen inside its first eight
  digits, is not found. An 8-digit TFN followed by a short number of up to
  three digits, or by four digits that are not a year, such as a house
  number, is not found either, nor is one joined by a hyphen to any digit.
- A value with only an invisible character between it and another number,
  or between an email address and a word, can be read as one longer value.
  The mask then covers both.
- A label with an invisible character inside it counts only on the value's
  own line.
- A passport or licence number with no label, such as one in a sentence, or
  one under a bare "Licence:" or "Document number:" with no "passport" on
  the line. Passport numbers in a machine-readable zone (MRZ) line are not
  read. A licence number of fewer than 4 digits, one written with both a
  space and a hyphen, one with a hyphen and another number straight after
  it, and one with a space and a number that is not a date straight after
  it, as in a year, are not found. Neither is a licence number grouped
  2-2-4, 4-2-2 or 2-2-2 that reads as a date. A number beside
  a licence label, such as a business licence or permit number, is masked as
  a driver licence number.
- A name with no label, title or greeting, such as one in a sentence, a name
  on the line below its label, and a first name or surname found once that
  appears again on its own. Other particles end a name: in "van der", only
  the words before "der" are masked. A title is read as written here (Mr,
  Dr), not in capitals (MR). "Dr" after a capitalised word is read as a
  street, as in "Kingfisher Dr", unless the word is a greeting or opens a
  sentence, such as Hi, Thanks, To or Yesterday; so a name after "Dr" and an
  ordinary capitalised word at the start of a sentence is missed. "Miss"
  straight after a word or a number, with only spaces between, is not read
  as a title unless the word is a greeting or opener or ends another name,
  and "Miss" joined to a word by a hyphen ("Near-Miss") is not a title
  either. An accent written as a separate combining mark belongs to the word
  before it, and so does an apostrophe or quote straight after a letter, as
  in "Hit 'n' Miss". "And" before "Miss" counts only after a found name or
  where a name could start. So a heading such as "Little Miss ...", "Hit
  And Miss ..." or "Hit 'n' Miss ..." is not a name, and a name after an
  ordinary word or a number and "Miss" is missed. After a colon, bullet,
  bracket, punctuation or the start of a line, "Miss" is a title, so a
  bracketed phrase such as "(Miss ...)" is read as a name.
- A capitalised phrase after a name label, such as "Name: Annual Report", is
  masked as a name, and so is a company name in a client-name field. A label
  such as "file name" or "company name" names a thing and is not read.

## Benchmark

The comparison uses labelled spans in synthetic text: fielded records, tables,
forms, JSON records, prose and text pasted from documents, names where the
document labels them, passport and driver licence numbers beside their labels,
plus negative cases that hold order numbers, references and dates
([how the data is made](bench/README.md)).
Results are scoped to the identifier kinds each system supports, and a match
needs the same kind and boundaries as the labelled span. The simple regex
baseline has no rule for names, so names are scored only for Caesura Trace.
The negative-case rate is the share of negative cases with any finding.
The cases were written alongside Caesura Trace's rules, so this is a
development set and its figures favour Caesura Trace. Accuracy on real
documents may differ.

| System | Precision | Recall | F1 | Negative-case rate | p50 latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| Caesura Trace | <!-- result: bench/results/latest.json#systems.caesura_trace.precision\|.1% -->98.6%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.recall\|.1% -->97.2%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.f1\|.1% -->97.9%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.false_positive_rate\|.1% -->4.3%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p50\|.3f ms -->0.270 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p95\|.3f ms -->0.617 ms<!-- /result --> |
| Simple regex baseline | <!-- result: bench/results/latest.json#systems.naive_regex.precision\|.1% -->34.5%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.recall\|.1% -->94.4%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.f1\|.1% -->50.6%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.false_positive_rate\|.1% -->84.0%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p50\|.3f ms -->0.035 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p95\|.3f ms -->0.091 ms<!-- /result --> |

Latency was measured on one machine (platform win-amd64). See the [saved result](bench/results/latest.json)
for each system's supported kinds, per-kind scores and run provenance.

To reproduce the figures from a checkout at the recorded commit:

~~~sh
python -m pip install -e .
caesura-trace bench --data bench/data/cases.jsonl --out bench/results/latest.json --repeat 3
python scripts/render_results.py
~~~

Accuracy figures should match exactly; latency depends on the machine.

Open [the offline demo page](docs/index.html) from the checkout to see the workflow.

## Licence

[Apache License 2.0](LICENSE).
