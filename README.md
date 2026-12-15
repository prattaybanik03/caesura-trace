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

Receipt verification finds an entry that was changed, or removed from the
middle of the chain. It does not detect the most recent entries being deleted,
the file being emptied, or the whole chain being rewritten with new hashes:
each of these still verifies as intact. To catch them, keep a copy of the last
entry's hash where the receipt's writer cannot change it, and compare.

## Benchmark

The comparison uses labelled spans in synthetic text: fielded records, tables,
forms, JSON records, prose and text pasted from documents, plus negative cases
that hold order numbers, references and dates ([how the data is made](bench/README.md)).
Results are scoped to the identifier kinds each system supports. Presidio is
scored on ABN, ACN, Medicare, TFN, email and phone, with its phone recognizer set
to region AU and its email check reading a bundled suffix list, so the run stays
offline. The negative-case rate is the share of negative cases with any finding.
The data is synthetic: these figures describe this dataset, not accuracy on real
documents.

| System | Precision | Recall | F1 | Negative-case rate | p50 latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| Caesura Trace | <!-- result: bench/results/latest.json#systems.caesura_trace.precision\|.1% -->98.5%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.recall\|.1% -->96.6%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.f1\|.1% -->97.5%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.false_positive_rate\|.1% -->7.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p50\|.3f ms -->0.161 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.caesura_trace.latency_ms.p95\|.3f ms -->0.384 ms<!-- /result --> |
| Simple regex baseline | <!-- result: bench/results/latest.json#systems.naive_regex.precision\|.1% -->39.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.recall\|.1% -->95.3%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.f1\|.1% -->56.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.false_positive_rate\|.1% -->97.1%<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p50\|.3f ms -->0.032 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.naive_regex.latency_ms.p95\|.3f ms -->0.083 ms<!-- /result --> |
| Presidio | <!-- result: bench/results/latest.json#systems.presidio.precision\|.1% -->84.0%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.recall\|.1% -->87.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.f1\|.1% -->85.8%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.false_positive_rate\|.1% -->20.0%<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.latency_ms.p50\|.3f ms -->8.073 ms<!-- /result --> | <!-- result: bench/results/latest.json#systems.presidio.latency_ms.p95\|.3f ms -->12.322 ms<!-- /result --> |

Latency was measured on one machine (platform win-amd64). See the [saved result](bench/results/latest.json)
for each system's supported kinds, per-kind scores and run provenance.

Open [the offline demo page](docs/index.html) from the checkout to see the workflow.

## Licence

[Apache License 2.0](LICENSE).
