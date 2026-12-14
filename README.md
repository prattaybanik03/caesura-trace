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
caesura-trace verify-receipt caesura_audit.jsonl
~~~

The offline demo creates a seeded synthetic sample. This separate example is the
redacted output from the first case in the synthetic benchmark dataset, using
`caesura-trace redact case.txt --out redacted.txt --map local-map.json --no-receipt`:

~~~text
Referral [wexnu] | NDIS: [AU_NDIS_1] | DOB: [DOB_1] | DVA: [AU_DVA_1]
~~~

Review redacted text before sharing it. Scanner rules cover supported identifier
forms and can miss others. The local map holds the original values. Keep it on
your machine and delete it when done. Use one writer per receipt file. Receipt
verification checks the recorded chain for inconsistencies. Keep a separate
trusted copy if you need to detect replacement of the whole chain.

## Benchmark

**Not yet measured.** The comparison uses planted spans in synthetic text and a
simple regex baseline. Any reported timings describe a single machine.

Open [the offline demo page](docs/index.html) from the checkout to see the workflow.

## Licence

[Apache License 2.0](LICENSE).
