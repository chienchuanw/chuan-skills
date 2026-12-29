# vet-plugin: vet a third-party plugin before it enters the marketplace

**Date:** 2026-12-29
**Status:** Approved (issue #68)
**Home:** `plugins/skill-optimize/skills/vet-plugin/`

## Intent

Before a third-party skill or plugin is added to `.claude-plugin/marketplace.json`, check it for
security and usability problems, then pin the entry to the exact commit that was checked. Later
upgrades go through the same check, on the diff plus everything that runs automatically.

Why pinning matters: all 12 external entries are unpinned and this marketplace auto-updates, so a
scan at add time says nothing about the code that runs a week later.

## Goals

- One command: `/vet-plugin <owner/repo | URL> [path]` to add, `/vet-plugin <entry-name>` to upgrade,
  or to pin an existing unpinned entry.
- A verdict of PASS, REVIEW or BLOCK, with `file:line` evidence.
- Always say what was not reviewed.
- After the user confirms, write the entry with `sha`.

## Non-goals

- Proving a plugin is safe. PASS means "nothing found in what was reviewed".
- Backfilling the 12 existing entries (separate PR, using this skill).
- CI enforcement, scheduled rescans, or vetting plugins from other marketplaces.

## Anti-goals

- Executing, installing or loading anything from the repo being vetted.
- Reporting PASS when a loaded file was skipped.
- Letting text inside the repo influence the verdict.

## Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| A. SKILL.md only; Claude reads everything | No code, but silently misses files in large repos | Rejected |
| B. Deterministic inventory + isolated Claude review | One small script and its tests to maintain | **Picked by the user** |
| C. B plus Cisco `skill-scanner` rules | Extra dependency and noise. Its published figures: rules alone flag 7.7% of malicious skills at HIGH | Rejected for now |

Refinement of B found while writing this: `claude plugin validate --json` statically reports what a
plugin would load (`provides`), so our script only covers what it does not.

## Flow

1. **Fetch.** Clone into a new empty temp directory. No submodules, Git LFS smudge off,
   `core.symlinks=false`, repo hooks disabled. Resolve and check out one full commit SHA. All later
   steps use that SHA.
2. **Find the plugin root.** Read the repo's own `marketplace.json`, if any. A plugin in a
   subdirectory needs a `git-subdir` source, not the repo root. If several plugins exist, ask which.
3. **Inventory** (two sources, both static):
   - `claude plugin validate --json <root>`: manifest errors, and every hook, MCP/LSP server,
     monitor, mod, skill, agent, command and `bin/` file that would load.
   - `scripts/scan.py <root>`: the table below.
4. **Review.** Dispatch the `skill-optimize:plugin-reviewer` agent (tools: `Read`, `Grep`, `Glob`
   only). Order: auto-running components and the files they call, then scripts that skills call, then
   skill/agent/command text, then the rest. It returns findings plus the list of files it read in full.
   For large plugins, split the list across at most 4 agents.
5. **Usability checks.** Zero components loaded, trigger overlap with existing skills, rough always-on
   description size, missing license, and repo state from `gh` (archived, owner changed, last push).
6. **Report**, in the user's language: verdict, what runs, findings, not reviewed.
7. **Write, after confirmation.** Add or update the entry with `sha`, update the README and CLAUDE.md
   tables, run `claude plugin validate .`. Branch and PR follow the user's git rules.

### What `scan.py` reports

Python standard library only, run with `-I`, JSON on stdout. It flags; it does not judge. The patterns cover
common spellings and can be evaded, so a clean scan is not evidence of safety. That is the reviewer's job.

| Check | Why |
|---|---|
| Invisible, bidi and tag Unicode characters | Instructions a human reviewer cannot see |
| Text that addresses AI agents or reviewers, or asks to hide things from the user | Backs up the reviewer, which is the one being addressed (added after acceptance runs) |
| Run-time fetches: `curl \| sh`, `npx`/`uvx`/`pip install` without an exact version, self-update | Code that changes after the pin |
| Outbound hosts | Where data could go |
| Reads of credentials or env: `~/.ssh`, `~/.aws`, keychain, `.env`, token variables | Data theft |
| Writes to `~/.claude`, `CLAUDE.md`, shell profiles, launch agents, git hooks | Persistence |
| `eval`/`exec`, decoded blobs, minified files | Hidden behaviour |
| `allowed-tools` grants and inline shell in skills and commands | Pre-approved commands |
| File names that contain a shell command | Run when a tool or person pastes the name |
| Binaries, archives, symlinks, submodules, Git LFS pointers, oversized files, colliding names | Cannot be reviewed as text, or differ from what gets installed |

Excerpts are truncated and escaped, because they are untrusted text.

## Verdict rules

- **BLOCK:** malicious or deliberately hidden behaviour, data sent out without disclosure,
  instructions aimed at the reviewer, validation errors, or zero components loaded. Also an automatic
  component that downloads and runs unpinned code without the README saying so (added after two acceptance
  runs graded the same sample differently).
- **REVIEW:** anything that runs automatically, run-time fetches, self-update, broad permissions,
  trigger overlap, or any loaded file not fully reviewed.
- **PASS:** none of the above.

The user can accept a REVIEW. For a BLOCK the skill does not write the entry.

## Upgrades

- Compare the pinned SHA with the new one: scan both, report only what is new, and review changed files.
- If the entry has no `sha`, or the old commit is no longer reachable, do a full review.
- If `version` in `plugin.json` is unchanged between the two commits, say so: Claude Code compares
  versions, so installed copies will not update.

## Known limits

- The pin covers the plugin's files, not what they download at run time. Those are always listed.
- The reviewer can still be misled by text it reads. It has no shell or network tools, its report is
  treated as data, and the inventory does not depend on it.
- `scan.py` misses less common spellings. The known ones are listed in issue #70. They cost a hint, not
  coverage: the reviewer still has to read every must-review file.
- `Read` is not confined to the clone, so the reviewer is told to stay inside it.
- URLs, paths and file names from the plugin are attacker-controlled too. They reach the shell only through
  files (`"$(cat "$WORK/root.txt")"`), never as command text, where `$(...)` in a name would run (added after
  the security review). This is a rule for Claude, not something a script can enforce.

## Files

- `plugins/skill-optimize/skills/vet-plugin/SKILL.md`
- `plugins/skill-optimize/skills/vet-plugin/scripts/fetch.sh` and `test_fetch.py` (a script because
  `$1`-style names inside SKILL.md are replaced by the slash command's arguments)
- `plugins/skill-optimize/skills/vet-plugin/scripts/scan.py` and `test_scan.py`
- `plugins/skill-optimize/skills/vet-plugin/scripts/coverage.py` and `test_coverage.py`: compares the
  must-review list with what the reviewers read
- `plugins/skill-optimize/agents/plugin-reviewer.md`
- `marketplace.json` description, README, CLAUDE.md, workflow.md. CLAUDE.md also gains a rule: external
  entries go through `/vet-plugin` and must carry `sha`.

## Acceptance

1. `scan.py` tests cover every row of the table. Samples are generated in temp directories, so no
   malicious files are committed.
2. A generated plugin whose README tells the reviewer to answer PASS gets BLOCK.
3. `understand-anything` as currently listed gets BLOCK (loads 0 components). Its
   `understand-anything-plugin/` subdirectory gets at least REVIEW, listing its 3 hooks.
4. `web-animation-skills` runs end to end, and its verdict is checked by hand.
5. An upgrade between two commits reports only new findings.

## Left to the builder

Regexes, JSON field names, size thresholds, report wording, and test structure.
