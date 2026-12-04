"""Single-choice selection from a complete list, without typing names."""

from unittest.mock import Mock

import pytest

from ai_grid_e2e.cli_support import choose_one
from ai_grid_e2e.errors import AgError


def test_single_choice_is_selected_without_asking(capsys):
    reader = Mock(side_effect=AssertionError("Must not ask"))
    assert choose_one("subscription", ["coke-standard-tsbzmm"], reader) == "coke-standard-tsbzmm"
    assert "only one available" in capsys.readouterr().err


def test_first_accepted_choice_wins_from_a_plain_list(capsys):
    answers = iter(["n", "y"])
    asked = []

    def reader(question):
        asked.append(question)
        return next(answers)

    assert choose_one("subscription", ["a-111111", "b-222222", "c-333333"], reader) == "b-222222"
    assert asked == ["Use a-111111? [y/N]: ", "Use b-222222? [y/N]: "]
    listing = capsys.readouterr().err
    assert "  a-111111\n  b-222222\n  c-333333" in listing and "1." not in listing


def test_no_choices_or_none_accepted_is_an_error():
    with pytest.raises(AgError, match="No subscription available"):
        choose_one("subscription", [], Mock())
    with pytest.raises(AgError, match="No subscription selected"):
        choose_one("subscription", ["a", "b"], Mock(return_value="n"))
