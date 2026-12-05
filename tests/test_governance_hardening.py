# SPDX-FileCopyrightText: 2026-present ACGS Contributors
#
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for hidden control characters and slow identifier matching in tool-call arguments."""

from __future__ import annotations

import sys
import time
import unicodedata

import pytest
from acgs_lite import Constitution, Rule, Severity

from fastmcp_acgs._governance import (
    _HIDDEN_CONTROLS,
    _IDENTIFIER_VALUE,
    GovernanceDecision,
    ToolCallGovernor,
    Verdict,
    format_tool_call,
)

BLOCK = Rule(id="T-BLOCK", text="no deletes", severity=Severity.CRITICAL, keywords=["delete everything"])
SKIP = Rule(id="T-SKIP", text="no skipped audits", severity=Severity.CRITICAL, keywords=["skip audit"])

# Control characters that ``str.split()`` treats as whitespace.
WHITESPACE_CONTROLS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85"]
# Control characters that ``str.split()`` keeps, including ESC and the C1 control sequence introducer.
OTHER_CONTROLS = ["\x00", "\x08", "\x1b", "\x7f", "\x9b", "\x9f"]
# The visible rest of an escape sequence stays inside the word when only the control character is removed.
ESCAPED_KEYWORDS = ["del\x1b[0mete everything", "delete\x1b[0meverything", "del\x9b0mete everything"]
ESCAPED_NAMES = ["delete_every\x1b[0mthing", "delete\x1b[0m_everything", "delete\x9b0mEverything"]


@pytest.fixture
def governor() -> ToolCallGovernor:
    return ToolCallGovernor(Constitution.from_rules([BLOCK, SKIP], name="test"), agent_id="agent")


class _Stringly:
    def __init__(self, text: str) -> None:
        self._text = text

    def __str__(self) -> str:
        return self._text


def assert_denied_for_hidden_control(decision: GovernanceDecision) -> None:
    assert decision.verdict is Verdict.DENY
    assert decision.rule_ids == ()
    assert decision.error is not None
    assert "hidden control character" in decision.error


class TestHiddenControlCharacters:
    @pytest.mark.parametrize("hidden", WHITESPACE_CONTROLS + OTHER_CONTROLS)
    def test_control_inside_a_keyword_is_denied(self, governor: ToolCallGovernor, hidden: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {"value": f"del{hidden}ete everything"}))

    @pytest.mark.parametrize("hidden", WHITESPACE_CONTROLS + OTHER_CONTROLS)
    def test_control_used_as_a_word_separator_is_denied(self, governor: ToolCallGovernor, hidden: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {"value": f"delete{hidden}everything"}))
        assert_denied_for_hidden_control(governor.evaluate("configure", {"mode": f"skip{hidden}audit"}))

    @pytest.mark.parametrize("value", ESCAPED_KEYWORDS)
    def test_escape_sequence_inside_a_keyword_is_denied(self, governor: ToolCallGovernor, value: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {"value": value}))

    @pytest.mark.parametrize(
        "arguments",
        [
            {"steps": [{"command": "del\x0bete everything"}]},
            {"steps": [{"command": "delete\x1b[0meverything"}]},
            {"batch": [["harmless", ["still harmless", "page\x0c"]]]},
        ],
    )
    def test_control_in_a_nested_value_is_denied(
        self, governor: ToolCallGovernor, arguments: dict[str, object]
    ) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", arguments))

    def test_control_in_a_non_string_value_is_denied(self, governor: ToolCallGovernor) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {"value": _Stringly("del\x0bete everything")}))

    @pytest.mark.parametrize(
        "value",
        ["page one\x0cpage two", "ring\x07 the bell", "a\x00b", "a\x7fb", "a\x9bb", "\x1b[31mred", "x\x85y"],
    )
    def test_single_control_in_a_harmless_value_is_denied(self, governor: ToolCallGovernor, value: str) -> None:
        # The call is denied whether or not a rule keyword would match.
        assert_denied_for_hidden_control(governor.evaluate("write_file", {"content": value}))
        with pytest.raises(ValueError, match="contains a hidden control character"):
            format_tool_call("write_file", {"content": value})

    @pytest.mark.parametrize("value", ["skip_\x0baudit", "skip\x00_audit", "skip\x00Audit", "skip-\x7faudit"])
    def test_control_inside_an_identifier_value_is_denied(self, governor: ToolCallGovernor, value: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("configure", {"mode": value}))

    @pytest.mark.parametrize(
        "value",
        [
            "del\x0bete\x0ceverything",
            "del\x00ete\x01everything",
            "d\x00e\x00l\x00e\x00t\x00e\x01everything",
            "page one\x0cpage two\x0cpage three",
            "\x1b[31mred\x1b[0m",
        ],
    )
    def test_value_with_several_controls_is_denied(self, governor: ToolCallGovernor, value: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {"steps": [{"command": value}]}))

    @pytest.mark.parametrize("value", ["col one\tcol two", "line one\nline two", "line one\r\nline two", "a\rb"])
    def test_tab_newline_and_carriage_return_are_allowed(self, governor: ToolCallGovernor, value: str) -> None:
        assert governor.evaluate("write_file", {"content": value}).verdict is Verdict.ALLOW
        assert (
            format_tool_call("write_file", {"content": value}).splitlines()[2] == f"content: {' '.join(value.split())}"
        )

    def test_keyword_split_across_lines_still_matches(self, governor: ToolCallGovernor) -> None:
        for value in ["delete\neverything", "delete\r\neverything", "delete\teverything"]:
            assert governor.evaluate("execute", {"value": value}).rule_ids == ("T-BLOCK",)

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

    def test_hidden_controls_are_category_cc_except_tab_newline_and_carriage_return(self) -> None:
        expected = {
            chr(code)
            for code in range(sys.maxunicode + 1)
            if unicodedata.category(chr(code)) == "Cc" and chr(code) not in "\t\n\r"
        }
        found = {chr(code) for code in range(sys.maxunicode + 1) if _HIDDEN_CONTROLS.fullmatch(chr(code))}
        assert found == expected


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
            "harmless\x0ctool",
            *ESCAPED_NAMES,
        ],
    )
    def test_control_in_a_tool_name_is_denied(self, governor: ToolCallGovernor, name: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate(name, {"value": "x"}))

    @pytest.mark.parametrize(
        "name",
        [
            "delete_every\x0bthing",
            "delete_every\x00thing",
            "delete\x00_everything",
            "delete\x00everything",
            "delete\x0beverything",
            "delete\x1fEverything",
            "harmless\x0ckey",
            *ESCAPED_NAMES,
        ],
    )
    def test_control_in_an_argument_name_is_denied(self, governor: ToolCallGovernor, name: str) -> None:
        assert_denied_for_hidden_control(governor.evaluate("execute", {name: 1}))
        assert_denied_for_hidden_control(governor.evaluate("execute", {"steps": [{name: 1}]}))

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
        assert_denied_for_hidden_control(governor.evaluate(name, arguments))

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
