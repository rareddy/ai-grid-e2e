"""Available groups are shown without numbering and selected independently."""

from pytest import CaptureFixture

from ai_grid_e2e.group_picker import select_groups


def choose(names: list[str], answers: list[str]) -> tuple[str, ...]:
    values = iter(answers)
    return select_groups(names, lambda _: next(values))


def test_no_group_is_selected_by_default() -> None:
    assert choose(["research", "engineering"], ["", ""]) == ()


def test_each_group_can_be_selected_independently() -> None:
    assert choose(["research", "engineering", "support"], ["yes", "n", "Y"]) == (
        "research",
        "support",
    )


def test_displays_whole_list_without_numbers_or_paging(capsys: CaptureFixture[str]) -> None:
    names = [f"team-{i:03d}" for i in range(30)]
    assert choose(names, ["n"] * 29 + ["y"]) == ("team-029",)
    output = capsys.readouterr().err
    for name in names:
        assert f"  - {name}\n" in output
    assert "Page" not in output
    assert "1." not in output


def test_empty_catalog_does_not_prompt(capsys: CaptureFixture[str]) -> None:
    assert choose([], []) == ()
    assert "No groups defined" in capsys.readouterr().err


def test_invalid_answer_reprompts_for_same_group() -> None:
    assert choose(["research", "engineering"], ["maybe", "yes", "no"]) == ("research",)


def test_duplicate_definitions_prompt_only_once() -> None:
    assert choose(["research", "research", "engineering"], ["n", "y"]) == ("engineering",)
