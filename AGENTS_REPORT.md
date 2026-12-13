# Use of coding agents in the TEG project

This is a historical record. The startup checks, Claude Code verification status, and test counts describe the stages at which they were recorded. See the [README](README.md) for the current implementation and verification commands.

## Initial review and scaffold

- **Tools and usage.** Codex helped review the repository and earlier decisions, verify application startup, and prepare the UC1 documentation. The initial report records the addition of a Claude Code rule and no verification in a Claude Code session at that stage.
- **Project configuration.** [`CLAUDE.md`](CLAUDE.md) imports the shared instructions in [`AGENTS.md`](AGENTS.md). The [Claude Code provider rule](.claude/rules/provider-tests.md) describes how to test integrations. The [UC1 verification skill](.agents/skills/verify-uc1/SKILL.md) helps verify changes against the UC1 criteria.
- **Initial verification.** The first review recorded successful Compose startup, the Streamlit-to-FastAPI connection, Qdrant readiness, and six passing backend scaffold tests.
- **What required correction.** The original description treated horizon and risk tolerance as optional inputs. The team clarified the scope in a conversation with the agent. The user provides only a company name or ticker. Horizon and risk assessment are part of the report.

## Company search

The team selected the SEC catalog for company identification and API providers for financial and price data. The original report attributes the company search and endpoint tests with fixed SEC responses to Codex. It records 14 passing backend tests in a container without network access, including ambiguous names and catalog failures. This section predates the current acquisition snapshot and its tests.

## CI verification

Codex verified the upstream action tags, pinned the existing workflow actions and Ruff, and checked that the pending Python formatting preserved syntax trees. Local Python 3.14.11 verification passed all 147 backend tests with provider credentials and the Qdrant URL cleared. Ruff lint, formatting and Compose validation passed. The [push run](https://github.com/elizuk/IAIG/actions/runs/49119455027) succeeded. Pull request execution remains unverified.

## Financial health integration

Codex connected the existing calculator to the shared snapshot service and added reporting-date and API/CLI evidence checks. All 154 offline backend tests passed, along with Ruff lint, formatting and Compose validation.
