# knowledge-kit

[Svenska](README.md) · **English**

Build, review, publish, and maintain source-backed knowledge packages that AI assistants can use through
skills and MCP.

A knowledge package collects facts about one well-defined subject. Each fact has an exact citation, a
date by which it must be checked against its source again, and a traceable review status: checked by an
AI agent, or reviewed and approved by a human expert. The package is plain files in a git repository:
YAML and Markdown. It builds into a versioned JSON export that a skill, an MCP server and a review web
app read.

The approach comes from an earlier project with source-backed guidance on work permits. The toolkit was
built for Swedish municipalities and regions, so the skills, the review web app and the tool's messages
are in Swedish. The ideas, the format and the code work for any subject.

## What is in the box

| Part | Where |
|---|---|
| The engine `kp`: validation, rules, export, review import, MCP server and review web app | `engine/` |
| The package template, a GitHub template repository | [knowledge-package-template](https://github.com/baraninja/knowledge-package-template) (separate repo) |
| Claude Code skills: `/create-knowledge-package`, `/create-knowledge-review-web`, `/create-knowledge-mcp`, `/distribute-knowledge-package`, `/maintain-knowledge-package` | `skills/` |
| An end-to-end test of the review cycle, with MCP and the web app | `scripts/e2e_review_cycle.py` |

```text
/create-knowledge-package     →  facts with citations, from the sources you give, plus a topic skill
/create-knowledge-review-web  →  an expert marks each fact Correct, Wrong or Unclear; kp review import records it
/create-knowledge-mcp         →  a read-only MCP server for the package
/distribute-knowledge-package →  a Copilot ZIP, a Claude Code plugin or a remote MCP kit, built and checked
/maintain-knowledge-package   →  facts checked against their sources again, by hand or on a schedule;
                                 changes become proposals for expert review
```

What the toolkit guarantees:

- **Every quote is checked.** `kp snapshot` saves the text of each source, and `kp verify-quotes` finds
  every quote in it.
- **A human approval is tied to one version.** A review applies to a fact's fingerprint. If the fact,
  its citation or its source changes, the fact shows as changed since review until an expert looks again.
- **Nothing is published by itself.** The skills build and check deliveries. You decide where and when
  they go out.
- **A passed review date means "check again"**, never "this rule has ended".

## Quickstart: from sources to a reviewed package, a skill and an MCP server

Allow a morning for a small package.

### 1. Install (once per computer)

You need [uv](https://docs.astral.sh/uv/), git and [Claude Code](https://claude.com/claude-code). Clone
both repos side by side:

```sh
git clone https://github.com/baraninja/knowledge-kit.git
git clone https://github.com/baraninja/knowledge-package-template.git
cd knowledge-kit
./install.sh                     # Windows (PowerShell): pwsh -File install.ps1
kp --version
```

The script installs `kp` with the MCP server through `uv tool`, stores the template's path and links the
skills into `~/.claude/skills`. Run it again at any time; nothing is duplicated. `./uninstall.sh` removes
the links and `kp` but leaves your packages alone. Start a new Claude Code session afterwards so that the
five commands show up.

Only need the engine, for example in CI?
`uv tool install "git+https://github.com/baraninja/knowledge-kit@v0.1.10#subdirectory=engine"`.

### 2. Create a package from your sources

Start Claude Code in the folder where the package should live. The skill's arguments are Swedish words:
*ämne* is the subject, *målgrupp* the audience, *avgränsning* the scope and *källor* the sources.

```text
/create-knowledge-package ./my-package ämne="…" målgrupp="…" avgränsning="…" källor="https://… https://…"
```

The skill creates the package from the template and saves the text of each source, PDFs included. It
writes 5–15 facts with exact citations and quotes, checks the quotes against the saved text and builds a
first edition. Give start pages as sources: the skill follows the links it needs. It also writes a
**topic skill** in `.claude/skills/<id>/`, which Claude Code asks you to approve. With it, Claude answers
questions on the subject from the package's facts and cites them.

At this point every fact is checked by an AI agent, but not yet reviewed by a person.

```sh
kp progress -C ./my-package      # which steps are done and what comes next
kp status -C ./my-package        # questions, review state, open questions and source conflicts
```

You can stop after any step. Run `/create-knowledge-package` again in the package folder to carry on.

### 3. Have an expert review it

```text
/create-knowledge-review-web ./my-package
```

The expert opens the review web app, marks each fact **Stämmer** (correct), **Fel** (wrong) or
**Oklart** (unclear) and exports the assessments to a file. Record them with a dry run first:

```sh
kp review import review-<name>.json -C ./my-package            # dry run
kp review import review-<name>.json -C ./my-package --apply
kp build -C ./my-package
```

Fix facts marked wrong or unclear with `/create-knowledge-package ./my-package`, and review them again.

### 4. Connect an MCP server

```text
/create-knowledge-mcp ./my-package
```

This adds a read-only server, `kp-<id>`, to the package's `.mcp.json` and tests it with real MCP calls.
The server has five tools: `search_facts`, `get_fact`, `get_source`, `get_note` and `get_package_info`. Every answer
carries the citations, the review status and the edition ID, so you can always see which content a user
got.

### 5. Hand it to your users

```text
/distribute-knowledge-package ./my-package form=copilot          # or form=claude-plugin, form=fjärr-mcp
```

| Form | How to try it |
|---|---|
| Copilot ZIP | Upload the ZIP file as a skill in Copilot Chat |
| Claude Code plugin | `claude plugin marketplace add <delivery>/marketplace`, then `claude plugin install <id>@<id>-katalog` |
| Remote MCP (*fjärr-mcp*) | `docker compose up -d --build` in `<delivery>/kit`, then connect with `connect/claude-code.mcp.json` |

Before expert review the delivery is a *test edition*, and the topic skill says so in every answer.
Publishing is a separate step you choose: `/distribute-knowledge-package ./my-package publicera`.

### 6. Keep it up to date

```text
/maintain-knowledge-package ./my-package
```

The skill picks sources whose review dates are near, and watch points for things that are published
regularly, such as next year's amounts. For each source, an agent compares the facts with the source's
current text. Confirmations that `kp` can verify only get new dates. Everything else becomes a proposal
with exact citations, as a draft pull request if you set that up. It can run on a schedule:
`claude -p "/maintain-knowledge-package /path/to/package schemalagd"`.

## The engine `kp` at a glance

```sh
kp new <dir> [--ref <tag>]              kp validate | build | status | show <id> | search "<query>"
kp progress [--json]                    kp topic-skill [--target package|plugin|copilot|remote]
kp snapshot <source-id> [--url|--file]  kp verify-quotes [--allow-missing]
kp review import <file> [--apply]       kp review-web [--port N | --check | --site <dir>]
kp mcp | mcp-config [--write] | mcp-check   kp mcp-http [--export-dir <dir>] [--port N]
kp package copilot|claude-plugin|remote-mcp kp check-delivery <delivery> [--docker]
kp recheck queue | brief <source> | import <file> [--apply] [--markdown]
kp upgrade-template [--ref <tag>] [--apply]   kp fact-types [<name> …] [--add]
kp diff <tag|dir>                       kp merge <copy> … [--base <tag|dir>] [--apply]
kp basis [<id>] [--record]              kp agent-review queue | import <file> | status
kp test run | lock | questions | blind | tally
```

The package format is described in the template's
[FORMAT.md](https://github.com/baraninja/knowledge-package-template/blob/main/FORMAT.md) (Swedish) and,
in short, in its [English README](https://github.com/baraninja/knowledge-package-template/blob/main/README.en.md).

## Tests

```sh
cd engine && uv run --extra mcp --group browser pytest && node --test "tests/js/*.test.mjs"
```

Tests and install scripts run on Ubuntu and Windows in CI on every push.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) (Swedish) before you open a pull
request. Issues and pull requests in English are fine.

## Licence

The toolkit is licensed under [Apache-2.0](LICENSE). The template has its own licence, CC0, so that
whoever creates a package chooses the licence for its content.
