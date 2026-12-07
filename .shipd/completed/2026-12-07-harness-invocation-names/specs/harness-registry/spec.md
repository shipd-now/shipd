## ADDED Requirements

### Requirement: Harness invocation pattern
id: harness-invocation-pattern

Every `HARNESSES` entry in `plugins/s/skills/build/scripts/harness_registry.py`
SHALL carry an `invoke` key: a string containing a `{command}` placeholder that,
formatted with a command id, gives the text a user types in that harness to run
the command. The values SHALL be `/shipd:{command}` for `claude-code`,
`/prompts:shipd-{command}` for `codex`, `/shipd-{command}.md` for `cline`,
`shipd-{command}` for `aider`, and `/shipd-{command}` for every other entry,
`opencode` included.

#### Scenario: OpenCode invokes commands as shipd-dash names
- **WHEN** the test suite reads `harness_registry.get("opencode")["invoke"]`
- **THEN** the value is `/shipd-{command}`, and `.format(command="build")`
  gives `/shipd-build`

#### Scenario: Every entry declares an invocation pattern
- **WHEN** the test suite iterates `HARNESSES`
- **THEN** every entry carries an `invoke` string containing `{command}`, and
  `claude-code`, `codex`, `cline`, and `aider` carry their listed exceptions
