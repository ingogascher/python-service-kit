"""Der Anfang eines Textes in ganzen Sätzen."""

import pytest

from python_service_kit.sentences import beginning


def sentence(length: int) -> str:
    """Ein Satz mit genau so vielen Zeichen."""
    return ("Wort" + " wort" * length)[: length - 2] + "x."


@pytest.mark.parametrize(
    ("text", "begun"),
    [
        pytest.param("", "", id="empty"),
        pytest.param(" \n ", "", id="only spaces"),
        pytest.param("Ohne Punkt", "Ohne Punkt", id="without an end"),
        pytest.param(sentence(50), sentence(50), id="exactly the limit"),
        pytest.param(f"{sentence(20)} {sentence(29)} Mehr.", f"{sentence(20)} {sentence(29)}", id="two fit"),
        pytest.param(f"{sentence(20)} {sentence(30)}", sentence(20), id="one character too long"),
        pytest.param("Erstens.\n\nZweitens.", "Erstens. Zweitens.", id="one paragraph"),
        pytest.param(
            f"Am 14. Januar am St. Patrick {sentence(40)}",
            "Am 14. Januar am St. Patrick Wort wort wort wort …",
            id="whole words",
        ),
        pytest.param("x" * 60, "x" * 48 + " …", id="one long word"),
    ],
)
def test_given_a_text_when_taking_its_beginning_then_whole_sentences_within_the_limit(
    text: str, begun: str
) -> None:
    # given
    longest = 50

    # when
    taken = beginning(text, longest)

    # then
    assert taken == begun


def test_given_a_higher_limit_for_the_first_sentence_when_taking_the_beginning_then_it_stays_whole() -> None:
    # given
    first = sentence(80)

    # when
    taken = beginning(f"{first} Danach kommt mehr.", 50, longest_first_sentence=80)

    # then
    assert taken == first
