## 1. Registry invocation pattern

- [x] 1.1 [req: harness-invocation-pattern] In
      `plugins/s/skills/build/tests/test_harness_registry.py`, add `"invoke"`
      to `ENTRY_KEYS`, and add a test asserting every entry's `invoke` contains
      `{command}`, that `opencode` is `/shipd-{command}`, `claude-code` is
      `/shipd:{command}`, `codex` is `/prompts:shipd-{command}`, `cline` is
      `/shipd-{command}.md`, `aider` is `shipd-{command}`, and every other entry
      is `/shipd-{command}`. Run it and observe it fail.
- [x] 1.2 [req: harness-invocation-pattern] In
      `plugins/s/skills/build/scripts/harness_registry.py`, add the `invoke`
      key after `name` in every `HARNESSES` entry with the values from 1.1, and
      add an `invoke` line to the key comment above `HARNESSES`. Confirm the
      registry tests pass.

## 2. Generator rewrite

- [x] 2.1 [req: harness-command-mentions] In
      `plugins/s/skills/build/tests/test_harness_generate.py`, add tests for
      the four scenarios of `harness-command-mentions`: opencode `plan`
      contains `/shipd-build` and matches no `/s:[a-z]`; the claude-code
      `forget` description is `"` quoted and names `/shipd:remember`; the
      repo-mode `onboard` reference payload names `/shipd-onboard next`; and
      `hg.localize("run /s:nope now", "/shipd-{command}")` is unchanged. Run
      them and observe them fail.
- [x] 2.2 [req: harness-command-mentions] In
      `plugins/s/skills/build/scripts/harness_generate.py`, add
      `REFERENCE_INVOKE`, `_S_COMMAND_RE`, and `localize()` exactly as
      `plan.md` `## Implementation` specifies.
- [x] 2.3 [req: harness-command-mentions] In
      `plugins/s/skills/build/scripts/harness_generate.py`, apply `localize`
      in `frontmatter_value`, `_yaml_head`, `_headers_head`, `render`,
      `render_conventions`, `render_agent`, and `_reference_payloads` with the
      signatures `plan.md` `## Implementation` specifies.
- [x] 2.4 [req: harness-command-mentions] In
      `plugins/s/skills/build/tests/test_harness_generate.py`, wrap the raw
      expectations with `hg.localize`: the forget-quoting test (lines 186-192)
      renders `claude-code` instead of `cursor` and expects
      `'"%s"' % hg.localize(hb.description("forget"), "/shipd:{command}")`;
      the body comparisons at lines 200 and 223 wrap `hb.render(...)` with
      `hg.localize(..., hr.get(<id>)["invoke"])`; the index test at line 250
      wraps `hb.description(command)` with
      `hg.localize(..., "shipd-{command}")`. Run
      `python3 -m unittest discover -s plugins/s/skills/build/tests` and
      confirm it reports OK.

## 3. Release

- [x] 3.1 [req: *] Bump `version` in `plugins/s/.claude-plugin/plugin.json`
      from `0.6.394` to `0.6.395`.

## Token usage breakdown

| Tool | Calls | Output tokens |
| --- | --- | --- |
| Bash | 39 | 14.9k |
| SubagentHandback | 2 | 1.6k |
| Agent | 3 | 1.0k |
| Monitor | 2 | 534 |
| (no tool) | 0 | 280 |
| **Total** | 46 | 18.4k |
