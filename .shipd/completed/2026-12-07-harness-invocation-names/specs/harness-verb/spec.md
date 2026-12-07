## ADDED Requirements

### Requirement: Command mentions use the harness invocation
id: harness-command-mentions

When the generator renders a file for a harness entry, it SHALL rewrite every
`/s:<command>` mention whose `<command>` is a body-template command id into
that entry's `invoke` pattern formatted with the id. The rewrite SHALL cover
the command body, the frontmatter or header description, the
`conventions-file` document, and agent files. Shared fallback reference files
SHALL rewrite the same mentions to `/shipd-<command>`. A `/s:` token naming no
body-template command SHALL stay unchanged.

#### Scenario: OpenCode's plan file hands off to /shipd-build
- **WHEN** `harness_generate.render(harness_registry.get("opencode"), "plan", refs=...)`
  runs
- **THEN** the text contains `/shipd-build` and contains no `/s:` command
  mention

#### Scenario: Claude Code repo commands use the colon namespace
- **WHEN** the claude-code `forget` file is rendered
- **THEN** its `description` frontmatter value names `/shipd:remember` and is
  double-quoted, because it carries a colon

#### Scenario: Shared references use the dash form
- **WHEN** the repo-mode fallback reference for `onboard` is generated
- **THEN** it names `/shipd-onboard next` and no `/s:onboard`

#### Scenario: An unknown command name is left alone
- **WHEN** `harness_generate.localize("run /s:nope now", "/shipd-{command}")`
  runs
- **THEN** it returns `run /s:nope now` unchanged
