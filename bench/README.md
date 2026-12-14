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

Generated numbers can coincide with issued identifiers. The cases exercise
specific formats and ambiguities. They cannot establish real-world accuracy.
