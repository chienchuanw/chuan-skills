---
name: gh-archive
description: >
  Capture the current state of a project by updating documentation at the end of a development session.
  Invokes the readme skill to refresh README.md and the planning-with-files skill to record project status
  in a doc/ or docs/ directory. Use after merging a PR, finishing a feature, wrapping up a coding session,
  or any time the user wants to snapshot where the project stands — even implicit phrases like "archive this",
  "wrap up the session", "document current status", "update project docs", "snapshot this repo", or
  "I'm done for today". Also use when the user says "end of session" or asks to prepare documentation
  before stepping away from a project.
---

# gh-archive

Capture the current state of a project at the end of a development session by orchestrating two existing skills: **readme** (for README.md) and **planning-with-files** (for project status tracking). This skill automates the documentation step you'd otherwise do manually before stepping away.

## Where the changes land

Documentation changes go through a PR like any other change. Pick the mode first:

- **In-PR mode** — only when a calling skill (such as `feature`) or the user asks for it. Update the docs on the feature branch and commit them there, so they merge with the code. If the branch already has an open PR and the caller will not push, offer to push; until then, report the commit as local only.
  - Update only docs the project already has: the README, status files, and any `docs/` page this branch makes wrong. Skip creating a docs directory or new files.
  - Skip a file when this branch gives it nothing new to say. No changes at all is a valid outcome.
  - Describe the work as of this PR. Do not write that it is merged or released.
  - Stage files by explicit path and follow the project's commit convention, with no attribution trailers.
- **Standalone mode** — everything else: a session wrap-up, usually on the base branch after a merge. Never commit to `main`, `master`, `dev`, or `develop`. Before editing, ask the user one question about where the snapshot goes:
  - on a base branch: a docs branch and PR, following the project's own branch convention
  - on an unmerged feature branch: this branch, or its own docs branch and PR. If it goes on this branch and a PR is already open, offer to push the commit; until it is pushed, report it as local only
  - if the user wants neither, leave the edits uncommitted and say so in the report

## Workflow

### Step 1: Gather session context

Understand what happened during this session so the documentation reflects reality:

- `git log --oneline -20` — recent commits
- `git branch --show-current` — current branch
- `gh pr list --state merged --limit 5` — recently merged PRs (skip if gh CLI is unavailable)
- `git diff --stat HEAD~10` — scope of recent changes (adjust range based on session length)

In in-PR mode, use the branch's own range instead (`git log origin/<base>..HEAD` and `git diff --stat origin/<base>...HEAD`; three dots in `git log` would also list other people's commits on the base).

Take note of key themes: what features were added, what bugs were fixed, what was refactored. This context informs both the README update and the status files.

### Step 2: Detect language

Check existing documentation for written language:

1. Read README.md if it exists
2. Check files in `doc/` or `docs/` if they exist
3. Use the detected language for all generated content
4. Default to English if no existing documentation is found

If the user explicitly specifies a language, use that instead regardless of what exists.

### Step 3: Detect or create documentation directory

Look for an existing documentation directory in this order:

1. `docs/` exists → use it
2. `doc/` exists → use it
3. Neither exists → create `doc/` with `mkdir -p doc` (standalone mode only)

Store the resolved path (e.g., `docs/` or `doc/`) as `{doc_dir}`. Every file created in Steps 5 must go inside this directory — never in the project root.

### Step 4: Update README.md

**In-PR mode:** do not invoke the readme skill, which may restructure the whole file. If a README exists, edit only the passages this branch makes wrong or incomplete. If none exists, skip this step.

**Standalone mode:** invoke the **readme** skill to update or create the project's README.md.

```
Skill: readme
```

The readme skill handles its own detection of project structure, metadata, and content. Let it do its job — no need to pre-process anything for it.

### Step 5: Update project status files

**In-PR mode:** edit the existing status files directly, adding only this branch's work. They may be in the project root rather than `{doc_dir}/`; if there are none, do not create them. Either way, also check the project's other `docs/` pages for anything this branch makes wrong (APIs, configuration, workflows) and correct those passages.

**Standalone mode:** invoke the **planning-with-files** skill to capture current project status.

```
Skill: planning-with-files
```

**Directory override:** The planning-with-files skill normally creates `task_plan.md`, `findings.md`, and `progress.md` in the project root. For gh-archive, all three files must go inside `{doc_dir}/` (the directory resolved in Step 3). Concretely:

- Write `{doc_dir}/task_plan.md` (not `./task_plan.md`)
- Write `{doc_dir}/findings.md` (not `./findings.md`)
- Write `{doc_dir}/progress.md` (not `./progress.md`)

In in-PR mode, update only the ones that already exist, wherever the project keeps them, and do not move files.

In standalone mode, if these files already exist in `{doc_dir}/`, update them to reflect the current session. If they exist in the project root but not in `{doc_dir}/`, move them into `{doc_dir}/` first, then update.

### Step 6: Report what was captured

Provide a brief summary:

- Whether README.md was created or updated, and what changed
- Which status files were created or updated in the documentation directory
- Key highlights from the session that were documented
- Where the changes are: the commit on the feature branch, the docs PR, or uncommitted edits
