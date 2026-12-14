"""SYNTHETIC Australian benchmark. No product imports or external records."""

import argparse
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from random import Random
from typing import Literal, Never

from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)


class Options(Record):
    seed: int
    out: Path


class Header(Record):
    synthetic: Literal[True] = True
    note: str = (
        "SYNTHETIC: every value is computed by bench/generate.py; no one's data."
    )
    schema_id: str = Field(default="caesura-bench-case/1", alias="schema")
    seed: int
    generator: str = "bench/generate.py"


class Span(Record):
    kind: str
    start: int
    end: int


class Case(Record):
    id: str
    category: Literal["clinical", "tax", "legal", "retail", "negative"]
    text: str = Field(repr=False)
    entities: tuple[Span, ...]


def valid(kind: str, digits: str) -> bool:
    """Independent checks for the numeric fields, before applying separators."""
    d = list(map(int, digits))

    def weighted(weights: tuple[int, ...]) -> int:
        return sum(x * y for x, y in zip(d, weights, strict=False))

    match kind:
        case "AU_TFN":
            return len(d) == 9 and weighted((1, 4, 3, 7, 5, 8, 6, 9, 10)) % 11 == 0
        case "AU_ABN":
            weights = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
            return len(d) == 11 and (weighted(weights) - 10) % 89 == 0
        case "AU_ACN":
            return len(d) == 9 and (weighted(tuple(range(8, 0, -1))) + d[8]) % 10 == 0
        case "AU_MEDICARE":
            return (
                len(d) in (10, 11)
                and 2 <= d[0] <= 6
                and weighted((1, 3, 7, 9) * 2) % 10 == d[8]
            )
        case "AU_IHI":
            total = sum(d[1::2]) + sum(2 * x - 9 * (x >= 5) for x in d[::2])
            return len(d) == 16 and digits.startswith("800360") and total % 10 == 0
        case "AU_BSB":
            return len(d) == 6
        case "AU_NDIS":
            return len(d) == 9 and digits.startswith("43")
    return False


def number(rng: Random, kind: str) -> str:
    # Rejection sampling avoids solving for a check digit or special remainders.
    prefix, width = {
        "AU_TFN": ("", 9),
        "AU_ACN": ("", 9),
        "AU_ABN": ("", 11),
        "AU_MEDICARE": ("", 10),
        "AU_IHI": ("800360", 10),
        "AU_BSB": ("", 6),
        "AU_NDIS": ("43", 7),
    }[kind]
    while True:
        value = prefix + f"{rng.randrange(10**width):0{width}d}"
        if valid(kind, value):
            return value


def phone(rng: Random, n: int) -> str:
    # ACMA, checked 2026-12-14. Only the four consecutive mobile suffixes.
    # https://www.acma.gov.au/phone-numbers-use-tv-shows-films-and-creative-works
    mobile = f"491 570 {rng.randrange(156, 160)}"
    area = rng.choice("2378")
    line = f"{area} 5550 {rng.randrange(10000):04d}"
    mobile_forms = ("0" + mobile, "+61 " + mobile)
    forms = (*mobile_forms, f"(0{area}) {line[2:]}", "0" + line, "+61 " + line)
    value = forms[n // 2 % len(forms)]
    return value.replace(" ", "") if n % 2 else value


def field(rng: Random, kind: str, n: int, alias: str) -> str:
    if kind == "AU_PHONE":
        return phone(rng, n)
    if kind == "EMAIL":
        domain = rng.choice(("com", "org", "net"))
        return f"{alias}.{rng.randrange(10000)}@example.{domain}"
    if kind == "DOB":
        day, month = rng.randint(1, 28), rng.randint(1, 12)
        year = rng.randint(1940, 2000)
        months = "January February March April May June July August September"
        name = (months + " October November December").split()[month - 1]
        forms = (
            f"{day}/{month}/{year}",
            f"{day:02d}-{month:02d}-{year}",
            f"{year}-{month:02d}-{day:02d}",
            f"{day} {name[:3]} {year}",
            f"{day} {name} {year}",
        )
        return forms[n % 5]
    if kind == "AU_DVA":
        war = (" ", "A", "BC", "DEF")[n // 2 % 4]
        serial = "".join(rng.choices("0123456789", k=7 - len(war)))
        return rng.choice("NVQSWT") + war + serial + ("B" if n % 2 else "")

    v = number(rng, kind)
    if kind == "AU_MEDICARE":
        grouped = f"{v[:4]} {v[4:9]} {v[9]}"
        irn = str(rng.randrange(10))
        cards = (
            v,
            grouped,
            v + irn,
            v + "/" + irn,
            v + "-" + irn,
            grouped + "/" + irn,
            grouped + "-" + irn,
        )
        return cards[n % len(cards)]
    if kind == "AU_ABN":
        return v if n % 2 else f"{v[:2]} {v[2:5]} {v[5:8]} {v[8:]}"
    width = 4 if kind == "AU_IHI" else 3
    separators = ("", " ", "-") if kind in ("AU_BSB", "AU_TFN") else ("", " ")
    return separators[n % len(separators)].join(
        v[i : i + width] for i in range(0, len(v), width)
    )


def negatives(rng: Random) -> Iterator[str]:
    for label in ("Order ID", "SKU", "Invoice", "Tracking"):
        for width in (9, 10, 11, 9, 10, 11):
            yield f"{label}: {rng.randrange(10 ** (width - 1), 10**width)}"
        for kind in ("AU_TFN", "AU_ABN"):
            yield f"{label}: {number(rng, kind)}"
    for label in ("TFN", "Medicare"):
        for _ in range(4):
            v = number(rng, "AU_" + label.upper())
            yield f"{label}: {v[:8]}{(int(v[8]) + 1) % 10}{v[9:]}"


def cases(seed: int) -> Iterator[Case]:
    rng = Random(seed)
    seen: Counter[str] = Counter()
    index = 0
    for i in range(48):
        for category, title, labels in (
            (
                "clinical",
                rng.choice(("Referral", "Discharge", "Review")),
                ("Medicare" if i % 2 else "DVA", "IHI" if i % 3 else "NDIS", "DOB"),
            ),
            (
                "tax",
                rng.choice(("Subject: BAS", "Subject: Tax return")),
                ("ABN", "ACN" if i % 2 else "TFN", "Email"),
            ),
            (
                "legal",
                rng.choice(("Intake", "Matter", "Retainer")),
                ("DOB", "Phone" if i % 2 else "Email", "BSB"),
            ),
            (
                "retail",
                rng.choice(("Ticket: Return", "Ticket: Delivery", "Ticket: Refund")),
                ("Email", "Phone"),
            ),
        ):
            index += 1
            alias = rng.choice(("qevix", "zunlo", "xyvri", "wexnu"))
            sep = rng.choice(("\n", " | ", " ; "))
            text = f"{title} [{alias}]"
            spans = []
            for label in rng.sample(labels, len(labels)):
                kind = (
                    label.upper()
                    if label in ("DOB", "Email")
                    else "AU_" + label.upper()
                )
                value = field(rng, kind, seen[kind], alias)
                seen[kind] += 1
                text += sep + label + ": "
                spans.append(
                    Span(kind=kind, start=len(text), end=len(text) + len(value))
                )
                text += value
            yield Case(
                id=f"case-{index:04d}",
                category=category,
                text=text,
                entities=tuple(spans),
            )
    for text in negatives(rng):
        index += 1
        yield Case(id=f"case-{index:04d}", category="negative", text=text, entities=())


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(2, "Expected --seed INTEGER --out FILE\n")


def main() -> None:
    parser = Parser(allow_abbrev=False)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = Options.model_validate(vars(parser.parse_args()))
    lines = [Header(seed=args.seed).model_dump_json(by_alias=True)]
    lines.extend(case.model_dump_json() for case in cases(args.seed))
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(("\n".join(lines) + "\n").encode())
    except (OSError, ValueError):
        raise SystemExit("Cannot write synthetic dataset") from None


if __name__ == "__main__":
    main()
