# Contributing

Thank you for helping. Bug reports, fixes and documentation changes are
welcome.

## Set up

Install [uv](https://docs.astral.sh/uv/) with its official installer, then
from a clone of this repository:

~~~sh
uv sync --locked
~~~

This creates `.venv` with Python 3.12 or later, the package in editable form
and the development tools pinned in `uv.lock`.

## Run the tests and checks

These are the checks CI runs on every push and pull request:

~~~sh
uv run pytest
uv run mypy
uv run ruff check .
uv run ruff format --check .
uv run python scripts/render_results.py --check
~~~

`mypy` runs in strict mode. The desktop window's test needs a display; on a
Linux machine without one, run the tests under `xvfb-run -a`.

If you change the rules, re-run the benchmark and regenerate the figures in
the README and the page from the saved result, as the README's Benchmark
section shows. Never edit a figure by hand.

## Test data is synthetic

All test and benchmark data is synthetic and computed from a seed, with the
project's own generators and checksum functions. Never type in, paste or
commit a real tax file number, Medicare number, name, address or any other
real identifier, in a test, a fixture, a commit message or an issue, and
never attach a file that holds one. A test file that holds identifier values
says SYNTHETIC near its top, and test names describe the kind of value, never
the value. Email addresses in examples use example.com, example.org or
example.net.

When you report a missed or wrong finding, describe it with made-up values in
the same format.

## Code

- `caesura_trace.core` holds the rules and does no file, clock, network or
  environment access. Input and output live outside it, in
  `caesura_trace.adapters`, the command line and the window.
- The package holds no network code, and a test checks that.
- No message, error, log or receipt may hold a found value.
- New dependencies need discussion in an issue first.

Keep each pull request to one change, with a test for the behaviour it adds
or fixes.

## Security issues

Do not report a vulnerability in a public issue. Follow
[SECURITY.md](SECURITY.md).

## Licence

Caesura Trace is licensed under the [Apache License 2.0](LICENSE). By
contributing, you agree that your contributions are licensed under the same
licence.
