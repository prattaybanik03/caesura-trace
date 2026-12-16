"""SYNTHETIC: every name is drawn from tests/trace/synthetic_names.py by seed.

Test IDs name the greeting, title or refusal, never a name.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from random import Random

import pytest

from tests.trace import synthetic_names as names
from tests.trace.test_names import found_alone, name_spans, scans_in_linear_time

GREETINGS = [
    ("Dear ", "dear"),
    ("Dear Mr ", "dear-title"),
    ("Mr ", "mr"),
    ("Mrs ", "mrs"),
    ("Ms ", "ms"),
    ("Miss ", "miss"),
    ("Mx ", "mx"),
    ("Dr ", "dr"),
    ("Dr. ", "dr-stop"),
    ("Prof ", "prof"),
    ("Prof. ", "prof-stop"),
]


@pytest.mark.parametrize(
    "greeting", [g for g, _ in GREETINGS], ids=[i for _, i in GREETINGS]
)
@pytest.mark.parametrize("make", [names.family, names.full], ids=["family", "full"])
def test_a_name_after_a_greeting_or_title_is_found(
    greeting: str, make: Callable[[Random], str]
) -> None:
    value = make(Random(len(greeting)))
    found_alone(f"I spoke with {greeting}{value} today.", value)


REFUSED = [
    ("Sir", "sir"),
    ("Madam", "madam"),
    ("Sir/Madam", "sir-or-madam"),
    ("Sir or Madam", "sir-then-madam"),
    ("Customer", "customer"),
    ("Client", "client"),
    ("Team", "team"),
    ("All", "all"),
    ("Colleagues", "colleagues"),
    ("Friend", "friend"),
    ("Member", "member"),
    ("Patient", "patient"),
    ("Applicant", "applicant"),
    ("Valued Customer", "valued"),
    ("Whom It May Concern", "whom-it-may-concern"),
    ("Hiring Manager", "hiring-manager"),
    ("Parents and Carers", "parents-and-carers"),
    ("Board Members", "board-members"),
    ("Everyone", "everyone"),
    ("Staff", "staff"),
]


@pytest.mark.parametrize(
    "lead", ["Dear ", "Name: ", "Client name: "], ids=["dear", "name", "client-name"]
)
@pytest.mark.parametrize("word", [t for t, _ in REFUSED], ids=[i for _, i in REFUSED])
def test_a_generic_word_is_not_a_name(lead: str, word: str) -> None:
    assert name_spans(f"{lead}{word},\nThanks") == []


@pytest.mark.parametrize(
    "before", ["Kingfisher", "12 Kingfisher"], ids=["street", "address"]
)
def test_dr_after_a_street_name_is_not_a_title(before: str) -> None:
    assert name_spans(f"{before} Dr {names.full(Random(23))} today") == []


OPENERS = [
    ("Hi", "hi"),
    ("Hello", "hello"),
    ("Thanks", "thanks"),
    ("Attention", "attention"),
    ("Contact", "contact"),
    ("Cc", "cc"),
    ("Yesterday", "yesterday"),
    ("Saw", "saw"),
]
TITLES = ["Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Dr.", "Prof", "Prof."]


@pytest.mark.parametrize("title", TITLES, ids=TITLES)
@pytest.mark.parametrize("opener", [o for o, _ in OPENERS], ids=[i for _, i in OPENERS])
def test_a_title_after_a_greeting_or_sentence_start_is_a_title(
    opener: str, title: str
) -> None:
    value = names.full(Random(len(opener) + len(title)))
    found_alone(f"{opener} {title} {value},\nSee you soon.", value)


@pytest.mark.parametrize("title", ["Mr", "Mrs", "Ms", "Mx", "Prof"])
def test_a_title_that_is_not_a_street_word_is_a_title_after_any_word(
    title: str,
) -> None:
    value = names.full(Random(24))
    found_alone(f"Kingfisher {title} {value} today", value)


@pytest.mark.parametrize(
    "text",
    [
        "Kingfisher Miss {} today",
        "We watched Little Miss Sunshine again",
        "Winner of the Little Miss Sunshine Award",
        "Little Miss Sunshine, Little Miss Brave",
        "Near-Miss Incident Report",
        "Hit-or-Miss Approach Works",
        "Top 10 Miss Universe finalists",
        "2019 Miss World Winner",
        "Hit And Miss Results",
        "Hit 'n' Miss {} Today",
        "Hit \u2019n\u2019 Miss {} Today",
        'Hit "n" Miss {} Today',
        unicodedata.normalize("NFD", "Caf\u00e9 Miss {} today"),
    ],
    ids=[
        "after-a-word",
        "film-title",
        "heading",
        "list-of-titles",
        "hyphen-compound",
        "hyphen-phrase",
        "after-a-count",
        "after-a-year",
        "after-and-in-a-heading",
        "after-a-word-in-apostrophes",
        "after-a-word-in-curly-apostrophes",
        "after-a-word-in-quotes",
        "after-a-word-ending-in-a-combining-accent",
    ],
)
def test_miss_after_an_ordinary_word_is_not_a_title(text: str) -> None:
    assert name_spans(text.format(names.full(Random(29)))) == []


MISS_STARTS = [
    ("Miss {}, thank you", "line-start"),
    ("Notes\nMiss {} rang back", "after-a-line-break"),
    ("id,Miss {},yes", "cell-start"),
    ("id\tMiss {}\tyes", "tab-cell-start"),
    ('"Miss {}"', "quoted"),
    ("We spoke. Miss {} will call.", "after-a-full-stop"),
    ("Done! Miss {} agreed.", "after-an-exclamation"),
    ("Hi, Miss {}.", "after-a-greeting-and-comma"),
    ("Thanks to Miss {} today.", "after-an-opener"),
    ("Patient name: Miss {}\n", "after-a-name-label"),
    ("To: Miss {}\n", "to-header"),
    ("Re: Miss {}\n", "re-header"),
    ("cc: Miss {}\n", "cc-header"),
    ("Attn: Miss {}\n", "attn-header"),
    ("From: Miss {}\n", "from-header"),
    ("Subject: Miss {}\n", "subject-header"),
    ("Patient: Miss {}\n", "field-colon"),
    ("Client: Miss {}\n", "client-colon"),
    ("- Miss {}\n", "hyphen-bullet"),
    ("* Miss {}\n", "star-bullet"),
    ("• Miss {}\n", "bullet-character"),
    ("1) Miss {}\n", "numbered-item"),
    ("<p>Miss {}</p>", "html-tag"),
    ("[Miss {}]", "bracketed"),
    ("Mr & Miss {}\n", "after-an-ampersand"),
    ("And Miss {} agreed.", "after-and-at-a-line-start"),
]


@pytest.mark.parametrize(
    "template", [t for t, _ in MISS_STARTS], ids=[i for _, i in MISS_STARTS]
)
def test_miss_where_a_name_can_start_is_a_title(template: str) -> None:
    value = names.full(Random(30))
    found_alone(template.format(value), value)


def test_each_miss_in_a_field_list_is_a_title() -> None:
    rng = Random(31)
    first, second = names.full(rng), names.full(rng)
    text = f"Attendees: Miss {first}, Miss {second}\n"
    start = text.index(first)
    later = text.index(second)
    assert name_spans(text) == [
        (start, start + len(first)),
        (later, later + len(second)),
    ]


def test_titles_are_read_in_linear_time() -> None:
    scans_in_linear_time("Dr Mr Ms " * 120_000)


def test_miss_after_and_and_a_found_name_is_a_title() -> None:
    rng = Random(32)
    first, second = names.full(rng), names.full(rng)
    text = f"Present: Mr {first} and Miss {second}\n"
    start = text.index(first)
    later = text.index(second)
    assert name_spans(text) == [
        (start, start + len(first)),
        (later, later + len(second)),
    ]


def titled_run(title: str) -> tuple[str, list[tuple[int, int]]]:
    """Two titled names in a row, and the span of each."""
    rng = Random(26)
    first, second = names.given(rng), names.given(rng)
    family = names.family(rng)
    text = f"Present: Ms {first} {title} {second} {family} today"
    one, two = text.index(first), text.index(f"{second} {family}")
    return text, [
        (one, one + len(first)),
        (two, two + len(second) + len(family) + 1),
    ]


@pytest.mark.parametrize("title", ["Mr", "Mrs", "Ms", "Miss", "Mx", "Prof"])
def test_a_title_inside_a_run_of_names_starts_a_new_name(title: str) -> None:
    text, spans = titled_run(title)
    assert name_spans(text) == spans


def test_dr_inside_a_run_of_names_ends_the_name_before_it() -> None:
    # "Dr" after a capitalised word reads as a street, so only the first name.
    text, spans = titled_run("Dr")
    assert name_spans(text) == spans[:1]
