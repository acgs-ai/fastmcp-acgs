# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). Entries for new releases are generated with `cz bump`.

## [Unreleased]

### Security

- A control character inside a tool name, an argument name or an argument value could hide a rule keyword.
  Python treats several of them as whitespace (vertical tab, form feed, U+001C to U+001F, NEL), so inside a
  word they split the word in two: `del<VT>ete` did not match a `delete` keyword and the call was allowed.
  A name or value that contains one control character (category Cc, except tab, newline and carriage return)
  is now also rendered with it removed and with it as a space, and rules are matched against every
  rendering. This also applies to identifier values such as `skip<NUL>_audit`.
- **Behaviour change:** a tool name, argument name or value with more than one such control character is
  denied, because each one could be a separator or sit inside a word, and no fixed set of renderings covers
  every combination. For a nested argument, the characters in all its names are counted together. This also
  denies text with raw terminal colour codes and text with several form feeds. Pass your own
  `tool_call_formatter` if your tools legitimately receive such values.
- Checking whether an argument value is a single identifier no longer takes exponential time on crafted
  values.

Not covered:

- Tab, newline and carriage return, and whitespace characters that are not control characters, such as
  no-break space, U+2028 or ideographic space. They are always read as word separators, like an ordinary
  space, so `del<CR>ete` and `del<NBSP>ete` do not match a `delete` keyword.
- Any other invisible character. Only control characters are handled here. Zero-width space and similar
  characters are not removed by acgs-lite 3.x, and characters such as the Hangul filler (U+3164) are not
  removed by any supported acgs-lite version.
- Values and argument names that are not strings, mappings or sequences (for example `bytes`, sets or
  dataclass instances). They are rendered with `str()`, which may escape control characters.

## 0.3.0 (2026-11-27)

### Added

- Experimental receipted effects (`fastmcp_acgs.effects`): `ReceiptedEffects` and `EffectBinding`, passed as
  `ACGSMiddleware(effects=...)`. Allowed or approved calls to bound tools are sent once through a FENCEABLE
  provider contract instead of running the tool body, keyed by a client idempotency key in `_meta`
  (`acgs/idempotency-key`) or a declared `idempotency_key` tool argument (`IDEMPOTENCY_ARGUMENT`), and return a
  signed `OutcomeReceipt` chained to a signed v2 decision receipt. Unknown outcomes are held for
  `ReceiptedEffects.reconcile`; BOUNDED/UNBOUNDED providers and unbound tools without `readOnlyHint` are denied.
  Bound tools are resolved through FastMCP first (disabled, unregistered and auth-refused tools are denied), their
  arguments are validated against the tool's input schema, and grant identities (`fastmcp-acgs:grant:v2:...`) are
  scoped to the authenticated caller. Failures after dispatch report the effect's real state and key instead of
  "not executed", and outcome receipts reach `on_outcome` at least once.

### Changed

- Require `acgs-lite>=4.0.0,<5` (and declare `jsonschema>=4.20.0,<5`) so receipted effects and `OutcomeReceipt`
  verification run natively without skips or coverage exclusions.
- Idempotency keys (from `_meta` or the argument) must be 16 to 128 characters from `A-Z a-z 0-9 _ -`.
- The call digest behind a receipted effect's key covers coerced validated caller arguments keyed by parameter
  name (including pydantic aliases) with canonical set ordering.

## 0.2.0 (2026-11-20)

### Added

- Offline `examples/deny_and_audit.py`: one allowed and one denied FastMCP tool call, with an application decision trail.
- Compatibility tests for nested JSON-native arguments and bytes/bytearray formatting against acgs-lite 4.0.0.

### Changed

- Document the compatibility matrix: acgs-lite 4.0.0 is tested in the locked environment, and the CI `test-min`
  job tests the 3.0.1 floor. Runtime support remains `acgs-lite>=3.0.1,<5`.
- Clarify that the adapter uses text validation and does not issue signed execution receipts.

## 0.1.0 (unreleased)

### Added

- `ACGSMiddleware`: a FastMCP middleware (`on_call_tool`) that checks each tool call's name and arguments
  against an ACGS constitution before the tool runs, and raises `ToolError` with the reason when it denies it.
- Review handling: `on_review="deny"` (default), or `on_review="elicit"`, which asks the client's user to approve
  the exact call through MCP elicitation on both protocol eras (`ctx.elicit()` on handshake connections, an
  `InputRequiredResult` round on 2026-07-28 connections). Declined, unsupported, failed and timed-out reviews deny
  the call.
- `review_timeout=` and `tool_call_formatter=` options; `ACGSMiddleware.evaluate`.
