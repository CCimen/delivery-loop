# Delivery Loop for Codex

Codex leads the work and asks Claude Code for a fresh assessment. The plugin adds one skill and no Git hooks. Installing it does not change Claude Code's own delivery workflow.

## Install

Use a Codex CLI with plugin support, Git, Python 3.9+ and a signed-in Claude CLI on PATH. Check that `claude --help` lists `--safe-mode`, `--restricted`, `--strict-mcp-config`, `--tools`, and the required effort levels. The runner fails if Claude lacks the requested capabilities. It never falls back to unrestricted execution.

```sh
codex plugin marketplace add CCimen/delivery-loop
codex plugin add delivery-loop@delivery-loop
codex plugin list -m delivery-loop --json
```

For a local checkout use `codex plugin marketplace add /path/to/checkout` in place of the first command. Start a new local Codex session. Ask “Use Claude Peer Loop to debate this design and test your disagreement” or “Cross-check the staged change and reuse the review before pushing.” To make this a project convention, add the following to the project's AGENTS.md if appropriate.

> Use delivery-loop:claude-peer-loop for substantial architecture decisions and behavior-changing commits. Check the outgoing range before pushing. Skip cosmetic changes. Respect local-only and data-sharing restrictions.

## Limits and privacy

See the [skill](skills/claude-peer-loop/SKILL.md) for examples and the effort table. The runner makes at most one Claude invocation per command. Use the same task ID for the lifetime of a decision or delivery. Every launch spends an attempt, including timeouts. Three attempts across revisions is the ceiling. This is a guard against accidental repetition. Changing both task and evidence or using a separate checkout creates a new scope.

The brief and any approved net diff go to Claude Code via stdin. The preview digest confirms which patch will be sent. It cannot detect secrets. Check the content yourself. Input limits are 16,000 bytes for the brief and 140,000 for the patch. Binary and submodule changes require separate inspection. The patch excludes unstaged edits and commit history. Claude runs in an empty non-Git directory to avoid automatic project context. The CLI may still supply its own system or account metadata. This is not a network sandbox. Claude Code retains its own session data for resumption.

A SQLite file per working root under `$XDG_STATE_HOME/delivery-loop` (default `~/.local/state/delivery-loop`) stores task IDs, hashes, session IDs, timestamps, model and responses. Responses can quote code. Protect this directory. The cache matches the brief, policy revision, profile, model alias, base, tree and patch digest. Change the brief if external assumptions change. A crashed attempt blocks overlapping calls for seven minutes and remains spent. A failed challenge invalidates the disputed answer. A successful exit means an assessment is available, even when Claude recommends blocking the change.

## Test without network access

From the repository root run `python3 -m unittest discover -s plugins/delivery-loop-codex/skills/claude-peer-loop/tests`. The tests use temporary Git repositories and a simulated reviewer.
