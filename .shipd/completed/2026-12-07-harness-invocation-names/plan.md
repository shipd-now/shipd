# harness-invocation-names
Status: verified
Planned-at: 48d182d64c3f14091f2de1d49c3d8c6e580524f4
Gated-hash: 675bcb1b8169

## Idea

Generated harness command files name follow-up commands the way each harness
invokes them, for example `/shipd-build` on OpenCode instead of `/s:build`.

### Motivation

OpenCode users run shipd as `/shipd-<command>`, but every generated command
file tells them to run `/s:<command>` next, a command their harness lacks. They
cannot copy the hand-off line, for example `/s:build` after a plan.

### Details

- Each harness registry entry gains an `invoke` pattern: `/shipd-{command}` by
  default, with four exceptions (`claude-code` `/shipd:{command}`, `codex`
  `/prompts:shipd-{command}`, `cline` `/shipd-{command}.md`, `aider`
  `shipd-{command}`).
- The generator rewrites `/s:<command>` mentions to that pattern in bodies,
  descriptions, the conventions file, and agent files.
- Shared fallback reference files take the majority form `/shipd-<command>`.
- Plugin version bump.

Affected capabilities: `harness-registry` (added requirement), `harness-verb`
(added requirement). Impact:
`plugins/s/skills/build/scripts/harness_registry.py`,
`plugins/s/skills/build/scripts/harness_generate.py`,
`plugins/s/skills/build/tests/test_harness_registry.py`,
`plugins/s/skills/build/tests/test_harness_generate.py`,
`plugins/s/.claude-plugin/plugin.json`.

### Non-goals

- The Claude Code plugin's own `SKILL.md` files keep `/s:<command>`; that
  harness exposes the `/s:` namespace.
- The body templates under `plugins/s/harness/` keep their authored `/s:`
  text; only the rendered output changes.
- `session_driver._opencode_rewrite` stays as it is. Rejected: moving it onto
  the registry `invoke` key, which is a refactor nobody asked for.
- No per-harness reference copies. Rejected: a per-harness refs root changes
  removal and status logic for a marginal gain (Q1).
- No user documentation edits.

## Implementation

- Registry: add `"invoke"` to every `HARNESSES` dict in `harness_registry.py`,
  placed after `"name"`, and document the key in the key list comment above
  `HARNESSES`. The registry holds no prompt text; the pattern is an
  identifier template like `repo_pattern`.
- Generator, in `harness_generate.py`:
  - `REFERENCE_INVOKE = "/shipd-{command}"`, the shared references' form.
  - `_S_COMMAND_RE = re.compile(r"/s:([a-z0-9-]+)")`.
  - `localize(text, pattern, base_dir=None)` returns `text` with each match
    whose group is in `harness_bodies.commands(base_dir)` replaced by
    `pattern.format(command=<group>)`; other matches stay unchanged.
  - `frontmatter_value(field, command, base_dir=None, invoke=None)` returns
    `localize(description, invoke, base_dir)` for `description` when `invoke`
    is given. `_yaml_head` passes `entry["invoke"]`.
  - `_headers_head(command, base_dir, invoke)` localizes its description line.
  - `render()` localizes the body with `entry["invoke"]`.
  - `render_conventions(base_dir=None, invoke="shipd-{command}")` localizes
    the finished text; `render()` passes `entry["invoke"]`.
  - `command_index()` stays as it is; it emits ids, not `/s:` mentions.
  - `render_agent()` localizes the agent body with `entry["invoke"]`.
  - `_reference_payloads()` localizes each reference with `REFERENCE_INVOKE`.
- Matching only known command ids guards against a stray `/s:` substring in a
  path or example. Greedy matching keeps `/s:plan-deep` whole.
- Status and drift reports compare disk against `render()`, so they stay
  consistent without change.

Risk: the in-flight `omp-native-skills` change also edits
`harness_registry.py` and modifies `registry-data`. This change adds a separate
requirement instead, so the specs do not collide; a text merge in the registry
file is the only overlap.

## Questions and answers

### Q1: Which command form do shared reference files use?
- **Question:** Fallback reference files are one copy shared by every harness
  in a mode. Options: (1) rewrite `/s:<command>` to `/shipd-<command>`;
  (2) leave `/s:<command>`; (3) render references per harness.
  Recommendation: (1).
- **Verdict:** INSUFFICIENT
- **Answered by:** USER
- **Answer:** Option 1, `/shipd-<command>`. That form is right for most
  harnesses, OpenCode included, and per-harness exceptions apply only to
  per-harness rendered files.
- **Queued:** q-harness-shared-reference-command-names

## Readiness attestation

### Problem and motivation

OpenCode users invoke `/shipd-<command>`, but generated files hand off with
`/s:<command>`.

Evidence:

- `plugins/s/skills/build/scripts/harness_registry.py:227` writes OpenCode
  commands as `.opencode/commands/shipd-{command}.md`.
- `plugins/s/harness/bodies/plan.md:94` tells the agent to end with `/s:build`.
- `plugins/s/skills/build/scripts/session_driver.py:204-207` already maps
  `/s:` to `/shipd-` for prompts sent to OpenCode, confirming the name.

### Scope and non-goals

The registry and generator change; skill sources and body templates do not.

Evidence:

- In scope: `harness_generate.render` (`harness_generate.py:193-216`),
  `_reference_payloads` (`harness_generate.py:528-540`), registry entries
  (`harness_registry.py:73-250`).
- Out of scope: `plugins/s/skills/*/SKILL.md`, `plugins/s/harness/bodies/`.

### Affected capabilities and files

Two capabilities gain one requirement each across five files.

Evidence:

- Capability `harness-registry`: new `harness-invocation-pattern`.
- Capability `harness-verb`: new `harness-command-mentions`.
- Tests that assert raw text: `test_harness_generate.py:186-202`, `:223`,
  `:245-250`; `test_harness_registry.py:42-43` (`ENTRY_KEYS`).
- Runnable premise: rendering opencode `plan` through `harness_generate.render`
  printed lines containing `/s:plan`, `/s:ask`, and `/s:build`; rendering
  opencode `forget` printed a description naming `/s:remember`.

### No open task-shaping decision

All decisions are settled.

Evidence:

- Per-harness invocation forms: settled from the registry's file layouts.
- New requirements rather than modifying `registry-data`: settled by the
  in-flight `omp-native-skills` delta that modifies it.
- Shared reference form: settled by the user, Q1.
