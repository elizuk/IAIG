# Use of Coding Agents in the TEG Project

## Tools and configuration

| Tool         | Usage and configuration                                                                                                                                                                                                                                                      |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OpenAI Codex | Main coding agent used for implementation, debugging, repository review, tests and documentation. Follows the shared [`AGENTS.md`](AGENTS.md) instructions.                                                                                                                  |
| Claude Code  | Configured as an alternative coding agent. [`CLAUDE.md`](CLAUDE.md) imports the shared instructions, and [`.claude/rules/provider-tests.md`](.claude/rules/provider-tests.md) defines integration-testing rules. Use in an actual Claude Code session has not been verified. |
| ChatGPT      | Supports project planning, discussion of technical approaches, preparation of coding tasks and review of implementation results.                                                                                                                                             |

`AGENTS.md` defines the project scope, architectural constraints, conventions and verification commands. The [UC1 verification skill](.agents/skills/verify-uc1/SKILL.md) provides a reusable procedure for checking changes against the acceptance criteria.

## Development workflow and agent contributions

Development is guided by the team rather than delegated entirely to coding agents. The agents propose technical approaches and implementation changes, while the team decides which suggestions to accept, reject or revise based on the project objectives, architecture and TEG requirements. Work is divided into small, bounded tasks with explicit acceptance criteria. Generated code and documentation are reviewed, and changes are verified through automated tests and selected live checks.

| Area             | Codex contribution                                                                  | Recorded verification                                                                                                                                               |
| ---------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Initial scaffold | Repository review, startup checks and UC1 documentation                             | Compose startup, Streamlit–FastAPI connectivity, Qdrant readiness; 6 tests passed                                                                                   |
| Company search   | SEC catalog lookup and tests with fixed provider responses                          | 14 offline tests passed, including ambiguity and provider failures                                                                                                  |
| CI               | Workflow action and Ruff version pinning, formatting checks                         | 147 tests passed without provider credentials; Ruff and Compose checks passed; [GitHub push run](https://github.com/elizuk/IAIG/actions/runs/49119455027) succeeded |
| Financial health | Calculator integration into the shared snapshot, reporting-date and evidence checks | 154 offline tests passed; Ruff and Compose checks passed                                                                                                            |
| Annual cash flow | Annual fact normalization, financial calculations and snapshot output               | 175 tests passed; Ruff and Compose checks passed; live AAPL CLI inputs matched the FY2026 10-K                                                                      |
| Annual P/E | Diluted EPS normalization, share-class and split checks, snapshot and CLI evidence | 188 offline tests passed. Ruff and Compose checks passed. Live AAPL close 338.65 USD divided by [FY2026 Item 8 diluted EPS](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) of 8.98 USD gave 37.71x on 2026-12-11. |
| Analysis context | Integrated annual performance, dated quality issues and evidence IDs | 190 offline tests passed. Ruff and Compose checks passed. Live AAPL CLI JSON round-tripped with 12 performance indicators and preserved price and split evidence. Three debt indicators lacked short-term borrowing data. |
| UC1 problem statement | Documented the target user, the proposed solution and the role of GenAI in [UC1](docs/uc1.md#user-problem-and-solution) | Documentation review only. No code or runtime behavior changed. |
| Dependency pins | Pinned direct backend and frontend requirements to the versions already used locally | Fresh Python 3.14 environments installed the pins. Backend suite: 190 passed. Ruff check, format check and `docker compose config --quiet` passed. Frontend resolved Streamlit 1.67.0 and requests 2.34.2. Docker images were not rebuilt. |
| Application logging | Shared log setup for FastAPI, the CLI and provider failures | Backend suite: 193 passed. New tests confirmed startup and Massive failure logs omit API keys. Ruff check, format check and `docker compose config --quiet` passed. Live log output from a Compose run was not checked. |
| Prompt templates | Added versioned UC1 prompt files and recorded the revision on each completion | Backend suite: 207 passed. New tests checked revision IDs, placeholder rendering and that a mocked completion returns `uc1_system@v1`. Ruff check, format check and `docker compose config --quiet` passed. Live OpenAI calls were not used. |
| Structured LLM outputs | Added schema-validated completions, model limits and handling for timeouts, refusals and incomplete responses | Backend suite: 212 passed. New tests checked schema validation, a schema mismatch, a timeout, a refusal and an incomplete response. Completions sent `max_output_tokens=4096` and `reasoning.effort=medium` and omitted `temperature`. Ruff check, format check and `docker compose config --quiet` passed. Live OpenAI calls were not used. |
| Model-call traces | Recorded model settings, latency and token usage for completions without secrets or message text | Backend suite: 214 passed. New tests confirmed a successful trace logs revision, latency and token counts, and that timeout traces omit the API key and prompt text. Ruff check, format check and `docker compose config --quiet` passed. Live OpenAI and LangSmith calls were not used. |
| Mocked LLM provider tests | Covered remaining OpenAI adapter paths with fixed Responses API payloads | Backend suite: 222 passed. New tests covered rate limits, server errors, connection failures, invalid JSON, empty completions, top-level `output_text`, invalid structured JSON and an unknown provider name. Health tests still start the app without an LLM key. Ruff check, format check and `docker compose config --quiet` passed. Live OpenAI calls were not used. |

Test counts represent historical checkpoints. Current verification commands are documented in the [README](README.md).

## What worked well

- Shared instructions and narrowly scoped tasks help maintain consistency with the project architecture, although they do not eliminate the need for repeated guidance.
- Agents were useful for extending data validation, implementing financial calculations and preparing automated tests for edge cases.
- Fixed provider responses enabled reproducible offline testing. Selected live checks provided additional verification against real financial data.
- Automated tests, linting and CI provided checks independent of the agent's implementation summary.

## Problems and human corrections

The following recurring problems were observed during development, despite the use of shared repository instructions.

| Problem or limitation                                                                                                                                 | Human intervention                                                                                                                                            |
| ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Agents gradually lose sight of the overall project goal during longer development sessions and tend to focus on the immediate task.                   | Restate the goal and current priorities, refer back to the implementation plan, and evaluate proposed changes against the overall architecture and MVP scope. |
| Agents do not consistently keep the TEG assessment requirements in mind.                                                                              | Remind them of the course requirements and check whether proposed work and its documentation contribute to the expected deliverables.                         |
| Generated code and documentation require review. Documentation in particular can become overly verbose or difficult for other team members to follow. | Review the implementation, request corrections where necessary, and ask agents to consolidate, shorten and clarify documentation for the team.                |
| Agent-proposed solutions are not necessarily the best fit for the project as a whole.                                                                 | Assess their relevance and trade-offs before accepting, rejecting or revising them. Retain human control over project direction and technical decisions.      |

Specific examples and verification limitations:

| Problem or limitation                                                                                              | Correction or current status                                                                                                                                                                   |
| ------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The initial agent-generated UC1 description treated investment horizon and risk tolerance as optional user inputs. | The team manually corrected the requirements and instructed the agent to revise the documentation. The only input is a company name or ticker; horizon and risk assessment are report outputs. |
| Windows console output capture required UTF-8 during cash-flow verification.                                       | UTF-8 output capture was selected before comparing AAPL CLI inputs with the annual filing.                                                                                                     |
| Not all environments and workflows have been verified.                                                             | Pull-request CI execution and Claude Code configuration loading remain unverified in the recorded checks.                                                                                      |

Human corrections include changes to requirements, rejection or redirection of agent proposals, and requests to revise code and documentation. Specific source-code changes made manually, rather than implemented by an agent following human feedback, have not yet been separately documented.

## Responsibility

Coding agents assist development but do not replace technical understanding, code review or testing. They are distinct from the LLM-driven investment agents developed within UC1. The team is responsible for every submitted line of code, including agent-generated contributions.

This report is maintained throughout development to record material agent contributions, unsuccessful attempts, human corrections and actual verification results.
