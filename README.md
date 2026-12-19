# Cheapskate

Cheapskate is a reproducible configuration and evaluation toolkit for reducing
avoidable context in Codex and Claude Code. It combines concise shared
instructions with clearly separated integrations for terminal output and code
navigation.

Cheapskate is currently an implementation candidate. It does not yet claim a
percentage reduction in total tokens or provider billing. Those claims require
the controlled, versioned evaluation described below.

<p align="center">
  <a href="https://ko-fi.com/gerson_dantas" target="_blank" rel="noopener noreferrer">
    <img src="https://github.com/GersonDantas/img/blob/b81c0ba4adb694a7a65a91f64f7a1670d4d5c101/qrcode.png" alt="Buy Me a Coffee" height="200">
  </a>
</p>

<p align="center">Enjoying Cheapskate? Support the project with a coffee ☕</p>

## Current scope

- Shared working and coding instructions.
- RTK terminal-output policy.
- Caveman lite conversational policy without proxy or middleware compression.
- CodeGraph routing for repositories that already contain an index.
- Explicit, on-demand Graphify routing for broad cross-source exploration.
- Generated adapters for Codex, Claude Code, and generic hosts.
- Public synthetic evaluation cases and private real-prompt collection.
- A reproducible baseline for before-and-after comparisons.

The macOS bootstrap prepares missing prerequisites and guides client logins.
The installer and dependency manifest support diagnosis, installation, audit,
update, rollback, and removal. Independent installation validation remains
scheduled before publication.

## macOS installation

From a local copy of the repository, preview the full setup, then apply it:

```sh
bash scripts/bootstrap.sh --dry-run
bash scripts/bootstrap.sh
```

The assistant detects missing Homebrew, Python 3.11+, Node.js/npm, pipx, Codex
CLI, and Claude Code. It asks before installing, checks both clients' login
status, and opens their interactive login flows when needed. It then previews
the Cheapskate installation, asks for its own confirmation, and runs `check`.
Credentials remain with the clients. Existing tools are reused.

The complete profile installs missing RTK, CodeGraph, and Graphify artifacts
with pinned hashes, migrates recognized RTK hooks, and registers CodeGraph MCP.
Existing instructions and unrelated configuration are preserved. For manual
installation or `--instructions-only`, use `scripts/cheapskate.py` with Python
3.11+. Use `--with-team` there for the optional Personal Agent Team.

See [installation and recovery](docs/installation.md) for prerequisites,
confirmation, version handling, runtime limitations, audit, and rollback.

## Windows installation

On Windows 11 x64, preview setup from PowerShell, then apply it:

```powershell
.\scripts\bootstrap.ps1 -DryRun
.\scripts\bootstrap.ps1
```

For an instructions-only installation with Python 3.11 or later:

```powershell
py -3.11 scripts/cheapskate.py install --instructions-only --dry-run
py -3.11 scripts/cheapskate.py install --instructions-only
py -3.11 scripts/cheapskate.py check
```

Use a local NTFS user directory. The installer preserves existing instructions
and supports update, audit, rollback and uninstall. The full profile provisions
Windows artifacts and registers the host integrations. Use `--with-team` for
the optional team plugin.
See [Windows installation and recovery](docs/windows.md).

## Repository layout

```text
shared/                 Portable source of behavioral instructions
codex/                  Standalone Codex instructions and host-specific rules
claude/                 Generated Claude imports and host-specific rules
generic/                Generated bundle for hosts without imports
scripts/                Generation and evaluation commands
evals/baseline/         Public immutable comparison baseline
evals/synthetic.jsonl   Public evaluation cases
evals/local/            Private ignored prompts and run artifacts
docs/                   Architecture and decision records
```

## Generate adapters

After editing the shared guides or changing the Claude imports in the script, run:

```sh
sh scripts/sync-instructions.sh
```

The script refreshes the Claude imports and the generic bundle. Maintain
`codex/AGENTS.md` and `codex/cheapskate-workflow.md` separately. The installer
adds the short Codex instructions and RTK guidance to the global
`AGENTS.md` and installs the detailed guide beside it. The agent reads
relevant sections when the task calls for them. Codex evaluations copy an
adjacent guide into the isolated Codex home when present.

## Preview the evaluation suite

The default command performs no provider calls:

```sh
python3 scripts/eval-suite.py
```

Run a selected public case only after reviewing the reported provider-call
count:

```sh
python3 scripts/eval-suite.py \
  --ids direct-answer \
  --hosts codex,claude \
  --run --max-calls 4 --timeout 75
```

The suite keeps model, effort, tools, and sandbox equal within each before/after
pair. It alternates execution order across pairs. Use the raw usage returned by
each host; keep RTK output estimates separate from provider token usage.

Runs retain per-arm metadata, raw events and partial failures in the private
output directory. A client failure does not prevent reporting the other client.
The default cap is eight planned client inference executions; client-internal
provider retries are outside this cap. See the
[benchmark protocol](docs/benchmark-protocol.md) for interpretation, quality
review and the distinction between text evaluation and full-tool scenarios.

The default evaluation settings are `gpt-6-sol` with medium effort for Codex and
the Claude Code `sonnet` alias with medium effort. Override them with
`CODEX_EVAL_MODEL`, `CODEX_EVAL_EFFORT`, `CLAUDE_EVAL_MODEL`, and
`CLAUDE_EVAL_EFFORT`. Reports intended for comparison or review must record an
exact resolved model rather than relying only on a moving alias.

## Private real prompts

Create a local preview from recent completed sessions:

```sh
python3 scripts/collect-real-prompts.py
```

The collector does not call a model. It redacts common secret and identifier
patterns, flags named references for human review, limits prompt length, and
writes private files under ignored `evals/local/` (mode `0600` on macOS,
user-only ACLs on Windows).

Review every generated item and select five to ten IDs. A real-prompt run also
requires the exact digest of the reviewed file:

```sh
python3 scripts/eval-suite.py \
  --source real \
  --ids codex-01,claude-01 \
  --approve-sha REVIEWED_SHA256 \
  --run
```

Changing the preview changes the digest and invalidates approval.

## Interpreting results

Compare more than response length:

- input, cached input, reasoning, and output tokens when exposed by the host;
- correct task completion;
- formatting and language requirements;
- unsupported claims and scope expansion;
- duration, failures, and repeated work;
- graph creation or synchronization cost when graph tools are evaluated.

Run every synthetic case once. Repeat divergences, failures, and critical cases
three times. Subjective quality requires blind human review. Do not add RTK,
Caveman, CodeGraph, or Graphify percentages together.

## Design boundaries

- RTK handles supported terminal output. Caveman handles conversational prose.
- CodeGraph is the default for precise code relationships only when indexed.
- Graphify is explicit and on demand for broad cross-source knowledge graphs.
- Cheapskate does not initialize graph indexes without the user's request.
- Personal Agent Team is optional and owns its own models, workflows, triggers,
  permissions, contracts, and limits.
- Credentials, sessions, caches, histories, private prompts, and local indexes
  never belong in this repository.

See [architecture](docs/architecture.md) and
[decision record](docs/decisions.md) for the rationale.

## Project status

The implementation supports macOS and native Windows x64. Run the offline
checks on macOS with:

```sh
python3 -m unittest discover -s tests -p 'test*.py'
python3 tests/test_bootstrap.py
sh tests/test-evaluators.sh
python3 tests/test_collect_real_prompts.py
```

The CI matrix exercises the installer and evaluators on Windows and macOS,
the PowerShell bootstrap with simulated clients, and pinned dependency
installation in a temporary Windows profile. Actual authenticated client
sessions on Windows 11 and macOS, live hook behavior, and controlled benchmarks
still need independent validation before a release. The historical `0.0.1`
tag remains unchanged while the next release is prepared.
