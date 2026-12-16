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
    schema_id: str = Field(default="caesura-bench-case/2", alias="schema")
    seed: int
    generator: str = "bench/generate.py"


class Span(Record):
    kind: str
    start: int
    end: int


Category = Literal[
    "clinical",
    "tax",
    "legal",
    "retail",
    "table",
    "form",
    "json",
    "prose",
    "noisy",
    "names",
    "documents",
    "negative",
]


class Case(Record):
    id: str
    category: Category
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
                and d[9] != 0  # the issue number is 1 to 9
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


class Text:
    """A case's text, built in order, with the span of each planted value."""

    def __init__(self) -> None:
        self.text = ""
        self.spans: list[Span] = []

    def add(self, *parts: str) -> "Text":
        self.text += "".join(parts)
        return self

    def value(self, kind: str, value: str) -> "Text":
        end = len(self.text) + len(value)
        self.spans.append(Span(kind=kind, start=len(self.text), end=end))
        self.text += value
        return self


# How people label a value in documents, and how systems name it in JSON.
WORDS = {
    "AU_TFN": ("TFN", "Tax file number", "Tax File No."),
    "AU_ABN": ("ABN", "Australian Business Number"),
    "AU_ACN": ("ACN", "Company ACN"),
    "AU_MEDICARE": ("Medicare", "Medicare card number"),
    "AU_NDIS": ("NDIS", "NDIS number"),
    "AU_PHONE": ("Phone", "Mobile"),
    "EMAIL": ("Email", "E-mail"),
    "DOB": ("DOB", "Date of birth"),
}
KEYS = {
    "AU_TFN": ("tfn", "tax_file_number", "clientTfn"),
    "AU_ABN": ("abn", "business_abn", "supplierAbn"),
    "AU_ACN": ("acn", "company_acn"),
    "AU_MEDICARE": ("medicare_no", "medicareNumber"),
    "AU_NDIS": ("ndis_number", "ndisParticipant"),
    "AU_PHONE": ("mobile", "phone_number"),
    "EMAIL": ("email", "contactEmail"),
    "DOB": ("dob", "dateOfBirth"),
}
PAIRS = (
    ("AU_TFN", "EMAIL"),
    ("AU_ABN", "AU_PHONE"),
    ("AU_MEDICARE", "DOB"),
    ("AU_NDIS", "EMAIL"),
    ("AU_ACN", "AU_PHONE"),
    ("AU_TFN", "DOB"),
)
NBSP = "\u00a0"


def mobile(rng: Random) -> str:
    return f"0491570{rng.randrange(156, 160)}"


def later_date(rng: Random) -> str:
    """An appointment or invoice date: not a date of birth."""
    return f"{rng.randint(1, 28)}/{rng.randint(1, 12)}/2025"


def birth_date(rng: Random, n: int) -> str:
    day, year = rng.randint(1, 28), rng.randint(1940, 2000)
    month = rng.choice(("January", "February", "March", "April", "May", "June"))
    ordinal = (
        "th" if 4 <= day <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    )
    forms = (
        f"{day}.{rng.randint(1, 12)}.{year}",
        f"{day}{ordinal} {month} {year}",
        f"{month} {day}, {year}",
        f"{day} {month[:3]}. {year}",
    )
    return forms[n % len(forms)]


def table(rng: Random, i: int, seen: Counter[str]) -> Text:
    kinds = PAIRS[i % len(PAIRS)]
    delimiter = (",", "\t", ";", " | ")[i % 4]
    generic = i % 5 == 4  # headers that name no identifier
    names = [
        ("ID", "Number")[j] if generic else rng.choice(WORDS[k])
        for j, k in enumerate(kinds)
    ]
    out = Text().add(delimiter.join(("Name", *names, "Order ref")))
    for row in range(3):
        out.add("\n", rng.choice(("qevix", "zunlo", "xyvri")), str(row), delimiter)
        for kind in kinds:
            out.value(kind, field(rng, kind, seen[kind], "row")).add(delimiter)
            seen[kind] += 1
        out.add(str(rng.randrange(10**8, 10**9)))
    return out


def form_layout(rng: Random, i: int, seen: Counter[str]) -> Text:
    out = Text().add(rng.choice(("Client details", "Intake form", "Claim form")))
    for j, kind in enumerate(PAIRS[i % len(PAIRS)]):
        label = rng.choice(WORDS[kind])
        value = field(rng, kind, seen[kind], "form")
        seen[kind] += 1
        style = (i + j) % 4
        if style == 0:
            out.add("\n\n", label, ":\n").value(kind, value)
        elif style == 1:
            out.add("\n\n", label, "\n    ").value(kind, value)
        elif style == 2:
            out.add("\n\n", label, " (as shown on the card):\n").value(kind, value)
        else:
            out.add("\n\n").value(kind, value).add(" (", label, ")")
    return out


def json_layout(rng: Random, i: int, seen: Counter[str]) -> Text:
    out = Text().add('{\n  "name": "', rng.choice(("qevix", "wexnu")), '",')
    for kind in PAIRS[i % len(PAIRS)]:
        out.add('\n  "', rng.choice(KEYS[kind]), '": "')
        out.value(kind, field(rng, kind, seen[kind], "json")).add('",')
        seen[kind] += 1
    return out.add('\n  "order_ref": "', str(rng.randrange(10**8, 10**9)), '"\n}')


def prose(rng: Random, i: int, seen: Counter[str]) -> Text:
    tfn, abn = number(rng, "AU_TFN"), number(rng, "AU_ABN")
    spaced = f"{tfn[:3]} {tfn[3:6]} {tfn[6:]}"
    out = Text()
    match i % 6:
        case 0:
            out.add("Hi, my tax file number is ").value("AU_TFN", tfn)
            out.add(" and I was born on ").value("DOB", birth_date(rng, i)).add(".")
        case 1:
            out.add("Please call me on ").value("AU_PHONE", "0" + mobile(rng)[1:])
            email = field(rng, "EMAIL", seen["EMAIL"], "prose")
            seen["EMAIL"] += 1
            out.add(" or write to ").value("EMAIL", email)
            out.add(" before the appointment on ", later_date(rng), ".")
        case 2:
            out.add("TFN: ").value("AU_TFN", spaced)
            out.add("\nThanks. To confirm, the number I gave you was ")
            out.value("AU_TFN", spaced).add(".")
        case 3:
            out.add("The ATO needs ").value("AU_TFN", tfn).add(" on the form.")
        case 4:
            out.value("AU_TFN", spaced).add(" is the number I gave the agent.")
        case _:
            out.add("My business ABN ").value("AU_ABN", abn)
            out.add(" was registered in ", str(rng.randint(1995, 2020)), ".")
    return out


def noisy(rng: Random, i: int, seen: Counter[str]) -> Text:
    out = Text().add(rng.choice(("Note", "Pasted from PDF", "Email body")))
    for item in (i % 8, (i + 4) % 8):
        tfn, abn, acn = (number(rng, k) for k in ("AU_TFN", "AU_ABN", "AU_ACN"))
        card, phone_number = number(rng, "AU_MEDICARE"), mobile(rng)
        out.add("\n")
        match item:
            case 0:
                written = NBSP.join((tfn[:3], tfn[3:6], tfn[6:]))
                out.add("TFN: ").value("AU_TFN", written)
            case 1:
                out.add("ABN: ").value(
                    "AU_ABN", f"{abn[:2]}-{abn[2:5]}-{abn[5:8]}-{abn[8:]}"
                )
                out.add("; ACN ").value("AU_ACN", f"{acn[:3]}-{acn[3:6]}-{acn[6:]}")
            case 2:
                local = phone_number[1:]
                written = f"+61 (0){local[:3]} {local[3:6]} {local[6:]}"
                out.add("Mobile: ").value("AU_PHONE", written)
            case 3:
                out.add("Phone: ").value(
                    "AU_PHONE", f"04 {phone_number[2:6]} {phone_number[6:]}"
                )
            case 4:
                out.add("TFN: ").value("AU_TFN", f"{tfn[:3]} {tfn[3:6]} {tfn[6:]}")
                out.add(" 2 dependants")
            case 5:
                written = f"{card[:4]} {card[4:9]} {card[9]} {rng.randrange(1, 10)}"
                out.add("Medicare: ").value("AU_MEDICARE", written)
            case 6:
                bsb = field(rng, "AU_BSB", 2, "noisy")  # the hyphenated form
                out.add("BSB: ").value("AU_BSB", bsb)
                out.add(
                    " Account: ",
                    f"{rng.randrange(10**3):03d} {rng.randrange(10**3):03d}",
                )
            case _:
                out.add("DOB: ").value("DOB", birth_date(rng, i))
    return out


LAYOUTS = (
    ("table", table),
    ("form", form_layout),
    ("json", json_layout),
    ("prose", prose),
    ("noisy", noisy),
)


def hard_negatives(rng: Random) -> Iterator[str]:
    def digits(width: int) -> str:
        return f"{rng.randrange(10**width):0{width}d}"

    for _ in range(10):
        yield f"Order ID: {digits(3)} {digits(3)} {digits(3)}"
    for _ in range(6):
        yield f"Ref: 0{digits(9)}"
    for _ in range(4):
        yield f"Appointment: {later_date(rng)} at 10am"
    for _ in range(4):
        yield f"Tracking: {digits(3)}-{digits(3)}-{digits(3)}"
    for _ in range(4):
        rows = (
            f"INV{digits(5)},{rng.randint(10, 999)}.00,{later_date(rng)}"
            for _ in range(3)
        )
        yield "\n".join(("Invoice,Amount,Date", *rows))
    for _ in range(2):
        yield f"Version {rng.randint(1, 9)}.{rng.randint(1, 12)}.2024 released"


# Invented combinations of common given and family names from many
# backgrounds. A drawn name is not a person.
_GIVEN = (
    "Jarrah Kirra Allira Minh Thao Wei Jian Priya Arjun Fatima Omar Eleni Nikos "
    "Giulia Marco Olivia Thomas Siosaia Zoë José"
)
_FAMILY = (
    "Mosby Nona Ahmat Nguyen Tran Nguyễn Wang Chen Sharma Patel Haddad Khoury "
    "Papadopoulos Georgiou Rossi Romano Smith Taylor Fifita García"
)
GIVEN, FAMILY = _GIVEN.split(), _FAMILY.split()
NAME_LABELS = (
    "Name",
    "Full name",
    "Patient name",
    "Client name",
    "Customer name",
    "Applicant name",
    "Surname",
    "Next of kin",
)


def person(rng: Random, n: int) -> str:
    given, family = rng.choice(GIVEN), rng.choice(FAMILY)
    forms = (
        f"{given} {family}",
        f"{given} {rng.choice(('van', 'de', 'bin', 'da', 'al'))} {family}",
        f"{given} {family}-{rng.choice(FAMILY)}",
        f"{given} {rng.choice(('O', 'D'))}'{rng.choice(('Brien', 'Souza', 'Neill'))}",
        f"{given} {rng.choice(GIVEN)} {family}",
        f"{given} {family}".upper(),
    )
    return forms[n % len(forms)]


def labelled_names(rng: Random, i: int) -> Text:
    """Names where the document labels them: fields, greetings, titles, tables."""
    out = Text()
    name = person(rng, i // 8)
    given, family = rng.choice(GIVEN), rng.choice(FAMILY)
    match i % 8:
        case 0:
            # The last of these puts the name on the line below its label:
            # a name the scanner is expected to miss.
            separator = ": " if i < 16 else ":\n"
            out.add("Intake form\n", rng.choice(NAME_LABELS), separator)
            out.value("NAME", name)
            out.add("\nReason: follow-up review")
        case 1:
            out.add('{\n  "firstName": "').value("NAME", given)
            out.add('",\n  "lastName": "').value("NAME", family).add('"\n}')
        case 2:
            out.add("Dear ").value("NAME", name)
            out.add(",\nThank you for your letter about the account.")
        case 3:
            out.add("Appointment with Dr ").value("NAME", family)
            out.add(" on Monday at 10am.")
        case 4:
            delimiter = (",", "\t", " | ", ";")[i // 8 % 4]
            out.add(delimiter.join(("Full name", "Ref")))
            for row in range(2):
                out.add("\n").value("NAME", person(rng, i // 8 + row))
                out.add(delimiter, f"r{row}")
        case 5:
            out.add("Surname: ").value("NAME", f"{family.upper()}, {given}")
            out.add("\nNotes: ").value("NAME", f"{given} {family}")
            out.add(" attended.")
        case 6:
            out.add("Client name: ").value("NAME", name)
            out.add("\nCalled back. ").value("NAME", name).add(" will visit.")
        case _:
            out.add("Referred by Ms ").value("NAME", f"{given} {family}").add(".")
    return out


def name_negatives(rng: Random) -> Iterator[str]:
    """Greetings and fields with no name, and names with no label."""
    yield "Dear Sir/Madam,\nPlease find the invoice attached."
    yield "Dear Valued Customer,\nYour order has shipped."
    yield "Dear All,\nThe office closes early on Friday."
    yield "Name: N/A"
    yield "Client name: TBC"
    yield "Name: the applicant must sign below."
    yield "File name: Annual Report"
    yield f"Company name: {rng.choice(FAMILY)} Holdings"
    yield "Delivery to 12 Kingfisher Dr Smithfield today."
    for _ in range(3):
        yield f"I met {rng.choice(GIVEN)} {rng.choice(FAMILY)} at the clinic."


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def digit_run(rng: Random, width: int) -> str:
    """Digits that never start with 0, so none reads as a phone number."""
    return str(rng.randint(1, 9)) + "".join(rng.choices("0123456789", k=width - 1))


def passport(rng: Random, n: int) -> str:
    """One or two letters and seven digits. No check digit exists."""
    return "".join(rng.choices(LETTERS, k=1 + n % 2)) + digit_run(rng, 7)


def licence(rng: Random, n: int) -> str:
    """A licence or card number in one of the shapes states use. It passes no
    other kind's check, so the kind of its span is not in doubt."""
    while True:
        group = str(rng.randint(32, 99))  # a first group of 2 that is no day
        value = (
            digit_run(rng, 8),
            digit_run(rng, 9),
            digit_run(rng, 10),
            rng.choice(LETTERS) + digit_run(rng, 7),
            "".join(rng.choices(LETTERS, k=2)) + digit_run(rng, 4),
            digit_run(rng, 7) + rng.choice(LETTERS),
            f"{digit_run(rng, 3)} {digit_run(rng, 3)} {digit_run(rng, 3)}",
            f"{group} {digit_run(rng, 2)} {digit_run(rng, 4)}",
            f"{digit_run(rng, 3)}-{digit_run(rng, 3)}-{digit_run(rng, 4)}",
        )[n % 9]
        digits = value.replace(" ", "").replace("-", "")
        if not digits.isdigit() or not any(
            valid(k, digits) for k in ("AU_TFN", "AU_ACN", "AU_MEDICARE")
        ):
            return value


PASSPORT_LABELS = ("Passport", "Passport No.", "Travel document number")
LICENCE_LABELS = (
    "Driver licence number",
    "Driver's licence",
    "Licence No",
    "DL number",
    "Licence card number",
)


def documents(rng: Random, i: int) -> Text:
    """Passport and licence numbers beside the labels documents give them."""
    out = Text()
    number, card = passport(rng, i), licence(rng, i)
    match i % 6:
        case 0:
            out.add("Travel details\n", rng.choice(PASSPORT_LABELS), ": ")
            out.value("AU_PASSPORT", number).add("\nNationality: AUS")
        case 1:
            out.add('{\n  "passportNumber": "').value("AU_PASSPORT", number)
            out.add('",\n  "driverLicenceNumber": "').value("AU_DRIVER_LICENCE", card)
            out.add('"\n}')
        case 2:
            out.add(rng.choice(LICENCE_LABELS), ": ").value("AU_DRIVER_LICENCE", card)
            out.add(", expiry ", later_date(rng))
        case 3:
            out.add("Name,Passport No.,Ref")
            for row in range(2):
                out.add("\n", rng.choice(("qevix", "zunlo")), ",")
                out.value("AU_PASSPORT", passport(rng, i + row)).add(f",r{row}")
        case 4:
            out.add("Document type: Passport | Document number: ")
            out.value("AU_PASSPORT", number)
        case _:
            out.add("Licence class C. Card number: ").value("AU_DRIVER_LICENCE", card)
            out.add("\nChecked ").value("AU_DRIVER_LICENCE", card).add(" again.")
    return out


def document_negatives(rng: Random) -> Iterator[str]:
    """Product codes and card numbers with no passport or licence label."""
    for _ in range(3):
        code = "".join(rng.choices(LETTERS, k=2)) + digit_run(rng, 7)
        yield f"SKU: {code}"
    yield f"Item {passport(rng, 1)} ships today."
    for grouped in (False, True):
        card = digit_run(rng, 16)
        if grouped:
            card = " ".join(card[j : j + 4] for j in range(0, 16, 4))
        yield f"Card number: {card}"
    yield f"Licence card number: {digit_run(rng, 16)}"
    for n in range(2):
        yield f"Card number: {licence(rng, n)}"
    yield f"Order {licence(rng, 2)} shipped."
    yield f"CRN: {digit_run(rng, 9)}{rng.choice(LETTERS)}"
    yield f"Document number: {passport(rng, 0)}"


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
    # Layouts and written forms seen in real documents, added after the cases
    # above so those stay as they were.
    for i in range(24):
        for category, layout in LAYOUTS:
            built = layout(rng, i, seen)
            index += 1
            yield Case(
                id=f"case-{index:04d}",
                category=category,
                text=built.text,
                entities=tuple(built.spans),
            )
    for text in hard_negatives(rng):
        index += 1
        yield Case(id=f"case-{index:04d}", category="negative", text=text, entities=())
    # Labelled names, added last so the cases above stay as they were.
    for i in range(24):
        built = labelled_names(rng, i)
        index += 1
        yield Case(
            id=f"case-{index:04d}",
            category="names",
            text=built.text,
            entities=tuple(built.spans),
        )
    for text in name_negatives(rng):
        index += 1
        yield Case(id=f"case-{index:04d}", category="negative", text=text, entities=())
    # Passport and licence numbers, added last so the cases above stay as
    # they were.
    for i in range(24):
        built = documents(rng, i)
        index += 1
        yield Case(
            id=f"case-{index:04d}",
            category="documents",
            text=built.text,
            entities=tuple(built.spans),
        )
    for text in document_negatives(rng):
        index += 1
        yield Case(id=f"case-{index:04d}", category="negative", text=text, entities=())


def json_line(case: Case) -> str:
    """One case as a JSON line. A tab is written \\u0009, not \\t, so no escape
    letter runs into the digits of a table cell after it."""
    if "\\" in case.text:
        raise ValueError("a case text holds a backslash")
    return case.model_dump_json().replace("\\t", "\\u0009")


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(2, "Expected --seed INTEGER --out FILE\n")


def main() -> None:
    parser = Parser(allow_abbrev=False)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = Options.model_validate(vars(parser.parse_args()))
    lines = [Header(seed=args.seed).model_dump_json(by_alias=True)]
    lines.extend(json_line(case) for case in cases(args.seed))
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(("\n".join(lines) + "\n").encode())
    except (OSError, ValueError):
        raise SystemExit("Cannot write synthetic dataset") from None


if __name__ == "__main__":
    main()
