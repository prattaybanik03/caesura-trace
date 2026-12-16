# Caesura Trace

Caesura Trace finds Australian identifiers in text files on your machine. It can
replace findings with reversible tokens and write a hash-chained receipt with
counts and rule versions. Commands run locally after installation.

## Install

From a local checkout with Python 3.12 or later:

~~~sh
python -m pip install .
caesura-trace --version
~~~

## Ask an AI about a document with the identifiers Trace finds replaced by tokens

Trace replaces each identifier it finds, such as a tax file number (TFN), with
a token like `[AU_TFN_1_K7QW2M]`. You ask an AI assistant about the redacted
text, and Trace then puts the original values back into its answer. The values
it replaced stay on your machine: the window holds them in memory, and the command line
keeps them in a map file.

Trace removes the identifier kinds it knows, listed under
[What it finds and what it misses](#what-it-finds-and-what-it-misses), not
names, street addresses or any other detail, and it can miss an identifier
written in a form it does not support. Redacted text is not automatically safe
to share: read it before you paste it anywhere.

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

The six characters at the end of each token are drawn fresh for every
redaction, so yours will differ from these examples. A map restores only
tokens with its own ending.

## Scan a folder

~~~sh
caesura-trace scan my-folder
~~~

`scan` takes a folder as well as a file. It lists the whole folder first, then
reads every UTF-8 text file under it, whatever its extension, in sorted order.
It prints one line per finding as `relative/path:line:col KIND`, with no
values:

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
between two of them, that pass the TFN, ABN, ACN, Medicare or IHI check are
shown as `file N (its name may hold an AU_TFN)`, naming each kind whose check
passed. Numbers that pass none of these checks, such as dates and version
numbers, are shown as they are.

N counts every entry the scan reports, skipped ones included, in the order of
the walk: names in each folder sorted by character code, and a folder's
contents at that folder's place. A skipped `.git` folder or link counts as one
entry. A folder the scan goes into is not counted itself.

A folder that holds more than 100,000 files is refused before any file is
read, with "folder holds more than 100,000 files; scan a smaller folder". The
limit counts folders as well as files. The command exits with code 2 and
writes no receipt.

With `--format json`, `scan` prints one JSON object:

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

~~~sh
caesura-trace ui
~~~

This opens a window on your machine. It starts on the built-in synthetic
sample, already scanned, with each finding highlighted and its kind written
beside it. From there:

- **Open file…** (Ctrl+O) opens a UTF-8 text file of up to 16 MiB.
- **Scan folder…** scans every text file in a folder, with the same rules and
  skips as `caesura-trace scan` on a folder. The status line shows its
  progress, and **Cancel scan** stops it. When it is done, a list shows each
  file with findings and its counts by kind, and the status line gives the
  skips by reason. A name that holds an identifier, or may hold one, is shown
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
NDIS numbers, Australian phone numbers, email addresses and dates of birth. It
does not look for names, street addresses, passport numbers or anything else.

How it decides:

- TFNs, ABNs, ACNs, Medicare numbers and IHIs must pass their checksums.
  Supported groups separated by spaces or no-break spaces can match without
  a label. TFNs, ABNs and ACNs also support hyphens between groups.
  A TFN, ABN, ACN or Medicare number written as one run of digits needs a label
  unless it matches a value already identified in the document.
- A DVA file number, BSB, NDIS number or date of birth needs an initial label.
  Phone numbers and email addresses need none.
- A label counts shortly before the value on the same line, at the end of the
  line directly above a value that starts its line, or at the head of the
  value's column in a table. Labels inside keys such as `tax_file_number` or
  `client_tfn` count.
- The scanner checks for repeats of identified values even without another
  label. Each copy still needs a supported format and clear boundaries. For
  example, a digit followed by a space before a grouped number can make it
  look like part of a longer number. Dates must repeat in the same spelling.

What it misses or gets wrong:

- A label written after the value, as in "(TFN)", two or more lines above it,
  or followed by other words on the line above.
- A table column whose header names no identifier, such as "ID".
- A camelCase key such as `clientTfn`.
- A TFN, ABN, ACN or Medicare number written as one run of digits in a sentence
  with no label.
- Some grouped numbers that are not identifiers, such as order numbers, pass a
  checksum and are masked as a TFN or ACN. A ten-digit number that starts with
  a zero can be masked as a phone number, and a number beside a BSB label, such
  as an account number, as a BSB.

## Benchmark

The comparison uses labelled spans in synthetic text: fielded records, tables,
forms, JSON records, prose and text pasted from documents, plus negative cases
that hold order numbers, references and dates ([how the data is made](bench/README.md)).
Results are scoped to the identifier kinds each system supports. Presidio is
scored on ABN, ACN, Medicare, TFN, email and phone, with its phone recognizer set
to region AU and its email check reading a bundled suffix list, so the run stays
offline. The negative-case rate is the share of negative cases with any finding.
The figures measure performance on this synthetic dataset. Accuracy on real
documents may differ.

| System | Precision | Recall | F1 | Negative-case rate | p50 latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| Caesura Trace | <!-- result: bench/results/latest.json#systems.caesura_trace.precision\|.1% -->98.5%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.recall\|.1% -->96.6%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.f1\|.1% -->97.5%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.false_positive_rate\|.1% -->7.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p50\|.3f ms -->0.149 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p95\|.3f ms -->0.352 ms<!-- /result --> |
| Simple regex baseline | <!-- result: bench/results/latest.json#systems.naive_regex.precision\|.1% -->39.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.recall\|.1% -->95.3%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.f1\|.1% -->56.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.false_positive_rate\|.1% -->97.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p50\|.3f ms -->0.031 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p95\|.3f ms -->0.080 ms<!-- /result --> |
| Presidio | <!-- result: bench/results/latest.json#systems.presidio.precision\|.1% -->84.0%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.recall\|.1% -->87.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.f1\|.1% -->85.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.false_positive_rate\|.1% -->20.0%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.latency_ms.p50\|.3f ms -->7.501 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.latency_ms.p95\|.3f ms -->11.213 ms<!-- /result --> |

Latency was measured on one machine (platform win-amd64). See the [saved result](bench/results/latest.json)
for each system's supported kinds, per-kind scores and run provenance.

Open [the offline demo page](docs/index.html) from the checkout to see the workflow.

## Licence

[Apache License 2.0](LICENSE).
