# SYNTHETIC Australian benchmark cases

From the repository root with the project environment active, run

```sh
python bench/generate.py --seed 1 --out bench/data/cases.jsonl
```

Use a disposable output path. The command replaces its contents. Rerun after
an interrupted write. The first JSON line records the seed and schema. Each
later line contains one case. In its decoded text, each entity occupies
`text[start:end]` in Python characters, including internal separators.

A seeded generator combines invented aliases, structured fields, reserved
email domains and [fictional phone numbers](https://www.acma.gov.au/phone-numbers-use-tv-shows-films-and-creative-works).
It checks numeric candidates independently of the scanner. Some commercial
references pass a checksum by design. Others carry a misleading label and a
damaged check digit. Both groups have empty entity lists.

After the original cases come five layouts that real documents use, 24 cases
each: tables (comma, tab, semicolon and pipe, some with headers that name no
identifier), forms (the label on the line above, the label after the value),
JSON records (snake_case and camelCase keys), prose (sentences, repeated values,
an unlabelled number), and pasted text (no-break spaces, hyphen groups,
`+61 (0)` phones, a number after the value, new date spellings). Thirty more
negative cases hold order numbers, references, appointment dates, invoices and
version strings. Some planted values are ones a rule-based scanner is expected
to miss.

Last come 24 cases with names where the document labels them: field labels,
JSON keys, greetings, titles, table columns, a `SURNAME, Given` field and a
labelled name that appears again. One puts the name on the line below its
label, which the scanner is expected to miss. Twelve more negative cases hold
greetings and fields with no name (`Dear Sir/Madam`, `N/A`), a file or company
name, a street ending "Dr" and names in sentences with no label. The names are
drawn from short lists of common given and family names from many
backgrounds. A drawn combination is not a person.

The same maintainers wrote these cases and Caesura Trace's rules, and revised
the rules while the cases existed. This is a development set, not a held-out
test, so its figures favour Caesura Trace.

Generated numbers can coincide with issued identifiers. The cases exercise
specific formats and ambiguities. They cannot establish real-world accuracy.
