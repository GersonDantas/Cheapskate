# Codex and Claude Code interoperability

`shared/` provides the portable policy for Claude Code and generic hosts.
Codex loads the short `AGENTS.md` and consults `cheapskate-workflow.md`
when the task needs more detail. Claude Code receives a generated file of
relative imports so the repository stays portable.

The installer copies sources into `~/.config/ai-instructions`. Global Codex and
Claude entry points contain generated bundles plus existing user instructions.
The installed Claude bundle embeds the shared content, avoiding relative import
resolution through a global symlink. The clone can move or disappear without
breaking the installation. Repository imports remain a maintenance adapter.

Host-specific rules stay in `codex/` and `claude/`. Shared policy must not be
copied into both host files manually.

Personal Agent Team is a Codex-only optional integration. Its plugin owns agent
configuration and injects its policy through its own trusted hook. Cheapskate
must not duplicate that policy in `AGENTS.md`.
