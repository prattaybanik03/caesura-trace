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

## Try it

~~~sh
caesura-trace demo --out sample.txt
caesura-trace scan sample.txt --format json
caesura-trace redact sample.txt --out redacted.txt --map local-map.json
caesura-trace rehydrate redacted.txt --out restored.txt --map local-map.json
caesura-trace verify-receipt caesura_audit.jsonl
~~~

`rehydrate` puts the original values back in place of the tokens, using the map
from the same redaction, and prints how many tokens it restored.

When `scan` finds a name, it adds a note on standard error that names are
found only where the text labels them.

The offline demo creates a seeded synthetic sample. This separate example is the
redacted output from the first case in the synthetic benchmark dataset, using
`caesura-trace redact case.txt --out redacted.txt --map local-map.json --no-receipt`:

~~~text
Referral [wexnu] | NDIS: [AU_NDIS_1_XM3SZT] | DOB: [DOB_1_XM3SZT] | DVA: [AU_DVA_1_XM3SZT]
~~~

The six characters at the end of each token are drawn fresh for every
redaction, so yours will differ. A map restores only tokens with its own
ending: `rehydrate` refuses a file from another redaction and writes nothing.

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
  fullwidth plus signs, slashes and at signs as their ASCII forms. A value is
  read both with and without its zero-width characters, so one inside a value
  does not hide it, and one between a value and a word or label separates
  them as a space would. The masked span still covers the characters as
  written.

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
- A value with only a zero-width character between it and another number,
  or between an email address and a word, can be read as one longer value.
  The mask then covers both.
- A label with a zero-width character inside it counts only on the value's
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
forms, JSON records, prose and text pasted from documents, plus negative cases
that hold order numbers, references and dates ([how the data is made](bench/README.md)).
Results are scoped to the identifier kinds each system supports. The simple
regex baseline has no name rule. Presidio is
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
