# SPDX-FileCopyrightText: 2026-present ACGS Contributors
#
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for hidden control characters and slow identifier matching in tool-call arguments."""

from __future__ import annotations

import time

import pytest
from acgs_lite import Constitution, Rule, Severity

from fastmcp_acgs._governance import _IDENTIFIER_VALUE, ToolCallGovernor, Verdict, format_tool_call

BLOCK = Rule(id="T-BLOCK", text="no deletes", severity=Severity.CRITICAL, keywords=["delete everything"])
SKIP = Rule(id="T-SKIP", text="no skipped audits", severity=Severity.CRITICAL, keywords=["skip audit"])

# Control characters that ``str.split()`` treats as whitespace.
WHITESPACE_CONTROLS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85"]
# Control characters that ``str.split()`` keeps.
OTHER_CONTROLS = ["\x00", "\x08", "\x7f", "\x9f"]


@pytest.fixture
def governor() -> ToolCallGovernor:
    return ToolCallGovernor(Constitution.from_rules([BLOCK, SKIP], name="test"), agent_id="agent")


class _Stringly:
    def __init__(self, text: str) -> None:
        self._text = text

    def __str__(self) -> str:
        return self._text


class TestHiddenControlCharacters:
    @pytest.mark.parametrize("hidden", WHITESPACE_CONTROLS + OTHER_CONTROLS)
    def test_control_inside_a_keyword_does_not_hide_it(self, governor: ToolCallGovernor, hidden: str) -> None:
        decision = governor.evaluate("execute", {"value": f"del{hidden}ete everything"})
        assert decision.verdict is Verdict.DENY
        assert decision.rule_ids == ("T-BLOCK",)

    @pytest.mark.parametrize("hidden", WHITESPACE_CONTROLS + OTHER_CONTROLS)
    def test_control_used_as_a_word_separator_does_not_hide_a_keyword(
        self, governor: ToolCallGovernor, hidden: str
    ) -> None:
        decision = governor.evaluate("execute", {"value": f"delete{hidden}everything"})
        assert decision.verdict is Verdict.DENY
        assert decision.rule_ids == ("T-BLOCK",)
        assert governor.evaluate("configure", {"mode": f"skip{hidden}audit"}).rule_ids == ("T-SKIP",)

    def test_control_in_a_nested_value_does_not_hide_a_keyword(self, governor: ToolCallGovernor) -> None:
        decision = governor.evaluate("execute", {"steps": [{"command": "del\x0bete everything"}]})
        assert decision.rule_ids == ("T-BLOCK",)

    def test_control_in_a_non_string_value_does_not_hide_a_keyword(self, governor: ToolCallGovernor) -> None:
        decision = governor.evaluate("execute", {"value": _Stringly("del\x0bete everything")})
        assert decision.rule_ids == ("T-BLOCK",)

    def test_value_with_a_whitespace_control_is_rendered_a_second_time_without_it(self) -> None:
        text = format_tool_call("execute", {"value": "del\x0bete everything"})
        assert text.splitlines() == [
            "tool: execute",
            "arguments:",
            "value: del ete everything",
            "value: delete everything",
        ]

    def test_value_with_another_control_is_rendered_without_it_and_with_a_space(self) -> None:
        text = format_tool_call("execute", {"value": "del\x00ete everything"})
        assert text.splitlines()[2:] == [
            "value: del\x00ete everything",
            "value: delete everything",
            "value: del ete everything",
        ]

    @pytest.mark.parametrize("value", ["skip_\x0baudit", "skip\x00_audit", "skip\x00Audit", "skip-\x7faudit"])
    def test_control_inside_an_identifier_value_does_not_hide_it(self, governor: ToolCallGovernor, value: str) -> None:
        decision = governor.evaluate("configure", {"mode": value})
        assert decision.verdict is Verdict.DENY
        assert decision.rule_ids == ("T-SKIP",)

    def test_identifier_reading_is_added_to_the_normalized_line(self) -> None:
        text = format_tool_call("configure", {"mode": "auto\x00_approve"})
        assert text.splitlines()[-1] == "normalized: auto approve"

    @pytest.mark.parametrize(
        "value",
        [
            "del\x0bete\x0ceverything",
            "del\x0bete\x0beverything",
            # One control inside the word and one between the words, in every mix of kinds.
            "del\x00ete\x01everything",
            "del\x00ete\x0beverything",
            "del\x0bete\x00everything",
            "delete\x00every\x0bthing",
            "d\x00e\x00l\x00e\x00t\x00e\x01everything",
            # Legitimate text can be hit as well.
            "page one\x0cpage two\x0cpage three",
            "\x1b[31mred\x1b[0m",
        ],
    )
    def test_value_with_several_controls_is_denied(self, governor: ToolCallGovernor, value: str) -> None:
        # Each such character could be a separator or sit inside a word, so no rendering is trustworthy.
        decision = governor.evaluate("execute", {"steps": [{"command": value}]})
        assert decision.verdict is Verdict.DENY
        assert decision.rule_ids == ()
        assert decision.error is not None
        with pytest.raises(ValueError, match="more than one hidden control character"):
            format_tool_call("execute", {"value": value})

    def test_value_with_one_control_and_no_rule_match_is_allowed(self, governor: ToolCallGovernor) -> None:
        assert governor.evaluate("write_file", {"content": "page one\x0cpage two"}).verdict is Verdict.ALLOW
        assert governor.evaluate("write_file", {"content": "ring\x07 the bell"}).verdict is Verdict.ALLOW

    def test_each_value_is_counted_on_its_own(self, governor: ToolCallGovernor) -> None:
        arguments = {"first": "page one\x0cpage two", "second": ["tab\x0bstop", "ring\x07"]}
        assert governor.evaluate("write_file", arguments).verdict is Verdict.ALLOW

    def test_unicode_spaces_are_word_separators(self, governor: ToolCallGovernor) -> None:
        for space in ["\u00a0", "\u2028", "\u3000"]:
            assert governor.evaluate("execute", {"value": f"delete{space}everything"}).rule_ids == ("T-BLOCK",)

    def test_values_without_controls_are_rendered_once(self, governor: ToolCallGovernor) -> None:
        arguments = {"value": "delete\n  nothing\tnow", "n": 3, "flag": True, "none": None}
        assert format_tool_call("execute", arguments).splitlines() == [
            "tool: execute",
            "arguments:",
            "flag: true",
            "n: 3",
            "none: null",
            "value: delete nothing now",
        ]
        assert governor.evaluate("execute", arguments).verdict is Verdict.ALLOW


class TestHiddenControlCharactersInNames:
    @pytest.mark.parametrize(
        "name",
        [
            "delete_every\x0bthing",
            "delete_every\x00thing",
            "delete\x00_everything",
            "delete\x00everything",
            "delete\x0beverything",
            "delete\x1fEverything",
        ],
    )
    def test_control_in_a_tool_name_does_not_hide_a_keyword(self, governor: ToolCallGovernor, name: str) -> None:
        decision = governor.evaluate(name, {"value": "x"})
        assert decision.verdict is Verdict.DENY
        assert decision.rule_ids == ("T-BLOCK",)

    @pytest.mark.parametrize(
        "name",
        [
            "delete_every\x0bthing",
            "delete_every\x00thing",
            "delete\x00_everything",
            "delete\x00everything",
            "delete\x0beverything",
            "delete\x1fEverything",
        ],
    )
    def test_control_in_an_argument_name_does_not_hide_a_keyword(self, governor: ToolCallGovernor, name: str) -> None:
        assert governor.evaluate("execute", {name: 1}).rule_ids == ("T-BLOCK",)
        assert governor.evaluate("execute", {"steps": [{name: 1}]}).rule_ids == ("T-BLOCK",)

    def test_tool_name_is_rendered_in_every_reading(self) -> None:
        assert format_tool_call("delete_every\x0bthing", {}).split("\n") == [
            "tool: delete_every\x0bthing",
            "tool: delete_everything",
            "tool: delete_every thing",
            "arguments:",
            "(none)",
            "normalized: delete every thing | delete everything",
        ]

    def test_argument_name_and_value_are_rendered_in_every_combination(self) -> None:
        assert format_tool_call("execute", {"mo\x00de": "a\x0bb"}).splitlines() == [
            "tool: execute",
            "arguments:",
            "mo\x00de: a b",
            "mo\x00de: ab",
            "mode: a b",
            "mode: ab",
            "mo de: a b",
            "mo de: ab",
        ]

    @pytest.mark.parametrize(
        ("name", "arguments"),
        [
            ("dele\x00te\x01everything", {}),
            ("execute", {"dele\x00te\x0beverything": 1}),
            ("execute", {"outer\x00": {"inner\x00": 1}}),
        ],
    )
    def test_name_with_several_controls_is_denied(
        self, governor: ToolCallGovernor, name: str, arguments: dict[str, object]
    ) -> None:
        decision = governor.evaluate(name, arguments)
        assert decision.verdict is Verdict.DENY
        assert decision.error is not None
        with pytest.raises(ValueError, match="more than one hidden control character"):
            format_tool_call(name, arguments)

    def test_names_without_controls_are_rendered_once(self) -> None:
        assert format_tool_call("send_email", {"reply to": "a@example.com"}).splitlines() == [
            "tool: send_email",
            "arguments:",
            "reply to: a@example.com",
            "normalized: send email",
        ]


class TestIdentifierPattern:
    @pytest.mark.parametrize("value", ["auto_approve", "skip-audit", "a_b_c", "disableLogging", "x1_y2", "aBc"])
    def test_accepts_single_token_identifiers(self, value: str) -> None:
        assert _IDENTIFIER_VALUE.match(value)

    @pytest.mark.parametrize(
        "value", ["", "plain", "two words", "_leading", "trailing_", "a__b", "1abc_def", "a.b", "aB"]
    )
    def test_rejects_everything_else(self, value: str) -> None:
        assert _IDENTIFIER_VALUE.match(value) is None

    def test_does_not_backtrack_exponentially(self) -> None:
        # The previous pattern roughly doubled its time with every repetition of this input.
        hostile = "A-" + "0A0-" * 25
        started = time.perf_counter()
        assert _IDENTIFIER_VALUE.match(hostile) is None
        assert time.perf_counter() - started < 1.0
