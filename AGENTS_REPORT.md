# Use of coding agents in the TEG project

- **Tools and usage.** Codex helped review the repository and earlier decisions, verify application startup, and prepare the UC1 documentation. At this stage, we also configured a rule for Claude Code. We have not yet tested its behavior in a Claude Code session.
- **Project configuration.** Shared instructions are in `AGENTS.md`, which imports `CLAUDE.md`. `.claude/rules/provider-tests.md` describes how to test integrations. `.agents/skills/verify-uc1/SKILL.md` helps verify changes against the UC1 criteria.
- **What worked.** During the first review, the stack started with Docker Compose. We verified the Streamlit-to-FastAPI connection, Qdrant readiness, and six backend scaffold tests.
- **What required correction.** The original description treated horizon and risk tolerance as optional inputs. The team clarified the scope in a conversation with the agent. The user provides only a company name or ticker. Horizon and risk assessment are part of the report.

For subsequent changes, we briefly document what the agent proposed, how we verified it, and what we actually corrected manually.

## Company search

The team selected the SEC catalog for company identification and API providers for financial and price data. Codex added company search and tests for the endpoint using saved SEC responses. In a container without network access, 14 backend tests passed, including ambiguous-name and catalog-failure cases.
