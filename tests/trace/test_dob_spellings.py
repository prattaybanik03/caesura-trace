"""SYNTHETIC: dates of birth are computed from a seed; test IDs name spellings only."""

import random
from calendar import isleap

import pytest

from caesura_trace.core.packs import Pack
from caesura_trace.core.scan import scan
from caesura_trace.packs import COMMON, DEFAULT_PACKS

RNG = random.Random(4711)
YEAR = RNG.randrange(1970, 2000)  # as DDMMYYYY or YYYYMMDD, only one reading is valid
YY = YEAR % 100
MONTH = RNG.randrange(1, 13)
DAY = RNG.randrange(13, 29)  # past 12, so day and month cannot swap
SMALL_DAY, SMALL_MONTH = RNG.randrange(1, 10), RNG.randrange(1, 10)
HOUR, MINUTE, SECOND = RNG.randrange(24), RNG.randrange(60), RNG.randrange(60)
FRACTION = RNG.randrange(1000)
ABBREV = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct")
MON = (*ABBREV, "Nov", "Dec")[MONTH - 1]
NAME = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)[MONTH - 1]
ISO = f"{YEAR}-{MONTH:02d}-{DAY:02d}"
CLOCK = f"{HOUR:02d}:{MINUTE:02d}"

SPELLINGS = {
    "compact-day-first": f"{DAY:02d}{MONTH:02d}{YEAR}",
    "compact-year-first": f"{YEAR}{MONTH:02d}{DAY:02d}",
    "iso-date-time-minutes": f"{ISO}T{CLOCK}",
    "iso-date-time-seconds-utc": f"{ISO}T{CLOCK}:{SECOND:02d}Z",
    "iso-date-time-fraction-ahead": f"{ISO}T{CLOCK}:{SECOND:02d}.{FRACTION:03d}+10:00",
    "iso-date-time-behind": f"{ISO}T{CLOCK}-05:30",
    "slash-short-year": f"{DAY:02d}/{MONTH:02d}/{YY:02d}",
    "slash-short-year-single-digits": f"{SMALL_DAY}/{SMALL_MONTH}/{YY:02d}",
    "hyphen-short-year": f"{DAY:02d}-{MONTH:02d}-{YY:02d}",
    "dots-short-year": f"{DAY:02d}.{MONTH:02d}.{YY:02d}",
    "hyphen-month-abbrev": f"{DAY:02d}-{MON}-{YEAR}",
    "hyphen-month-abbrev-short-year": f"{DAY:02d}-{MON}-{YY:02d}",
    "hyphen-month-abbrev-upper": f"{DAY:02d}-{MON.upper()}-{YY:02d}",
    "space-month-abbrev-short-year": f"{DAY} {MON} {YY:02d}",
    "sept-spaced": f"{DAY} Sept {YEAR}",
    "sept-hyphen": f"{DAY:02d}-Sept-{YEAR}",
    "year-first-slash": f"{YEAR}/{MONTH:02d}/{DAY:02d}",
    "month-name-comma": f"{DAY} {NAME}, {YEAR}",
}


def found(text: str, packs: tuple[Pack, ...] = DEFAULT_PACKS) -> list[tuple[str, str]]:
    return [(f.kind, text[f.start : f.end]) for f in scan(text, packs=packs).findings]


@pytest.mark.parametrize("written", SPELLINGS.values(), ids=SPELLINGS.keys())
def test_dob_spelling_is_found_whole(written: str) -> None:
    assert found(f"DOB: {written} (recorded)") == [("DOB", written)]


IMPOSSIBLE = {
    "compact-day-first-no-day-31": f"31{4:02d}{YEAR}",
    "compact-day-first-month-13": f"{DAY:02d}13{YEAR}",
    "compact-year-first-month-13": f"{YEAR}13{DAY:02d}",
    "compact-year-first-no-day-31": f"{YEAR}{11:02d}31",
    "iso-date-time-no-day-31": f"{YEAR}-{6:02d}-31T{CLOCK}",
    "iso-date-time-hour-25": f"{ISO}T25:{MINUTE:02d}",
    "slash-short-year-month-13": f"{DAY:02d}/13/{YY:02d}",
    "slash-short-year-no-leap-day": f"29/02/{(YEAR | 1) % 100:02d}",
    "hyphen-short-year-no-day-31": f"31-{9:02d}-{YY:02d}",
    "dots-short-year-month-13": f"{DAY:02d}.13.{YY:02d}",
    "hyphen-month-abbrev-no-day-31": f"31-Apr-{YEAR}",
    "sept-no-day-31": f"31 Sept {YEAR}",
    "year-first-slash-month-13": f"{YEAR}/13/{DAY:02d}",
    "month-name-comma-no-day-31": f"31 June, {YEAR}",
}


@pytest.mark.parametrize("written", IMPOSSIBLE.values(), ids=IMPOSSIBLE.keys())
def test_impossible_dob_spelling_is_not_found(written: str) -> None:
    assert [kind for kind, _ in found(f"DOB: {written}")] == []


@pytest.mark.parametrize("sep", ["/", "-", "."], ids=["slash", "hyphen", "dots"])
def test_a_two_digit_year_may_be_read_in_the_2000s(sep: str) -> None:
    # A leap day whose short year is a leap year only in the 2000s reading.
    short = next(y for y in range(100) if isleap(2000 + y) and not isleap(1900 + y))
    written = sep.join(("29", "02", f"{short:02d}"))
    assert found(f"DOB: {written} (recorded)") == [("DOB", written)]


@pytest.mark.parametrize(
    "label", ["", "Ref: ", "Order number "], ids=["bare", "ref", "order"]
)
@pytest.mark.parametrize(
    "spelling", ["compact-day-first", "compact-year-first", "slash-short-year"]
)
def test_dob_spelling_needs_a_dob_label(label: str, spelling: str) -> None:
    assert found(f"{label}{SPELLINGS[spelling]} today") == []


def test_eight_digits_respect_the_loaded_date_orders() -> None:
    day_first, year_first = (
        SPELLINGS["compact-day-first"],
        SPELLINGS["compact-year-first"],
    )
    text = f"DOB: {day_first}\nDOB: {year_first}"
    for orders, expected in (
        (("DMY",), [day_first]),
        (("YMD",), [year_first]),
        (("MDY",), []),
        ((), []),
    ):
        pack = Pack(name="ZZ", version=1, kinds=(), date_orders=orders)
        assert [value for _, value in found(text, (COMMON, pack))] == expected, orders


def test_month_first_eight_digits_under_month_first_order() -> None:
    month_first = f"{MONTH:02d}{DAY:02d}{YEAR}"
    mdy = Pack(name="ZZ", version=1, kinds=(), date_orders=("MDY",))
    assert found(f"DOB: {month_first}", (COMMON, mdy)) == [("DOB", month_first)]
    assert found(f"DOB: {month_first}") == []
