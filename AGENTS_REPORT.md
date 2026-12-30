# Use of Coding Agents in the TEG Project

## Tools and oversight

The team scopes tasks, decides which proposals to accept and remains responsible for review, testing and submitted code. Coding assistants are separate from the investment agents in UC1.

- OpenAI Codex assists implementation, debugging, tests and documentation under [shared instructions](AGENTS.md) and the [UC1 verification skill](.agents/skills/verify-uc1/SKILL.md).
- ChatGPT supports planning, task preparation and technical review.
- Claude Code has [shared instructions](CLAUDE.md) and [provider testing rules](.claude/rules/provider-tests.md). Actual use and configuration loading remain unverified.

## Codex contributions and verification

Counts are historical checkpoints. See [current checks](README.md#quality-checks). Pull-request CI remains unverified.

| Area | Contribution | Recorded verification |
| --- | --- | --- |
| Initial scaffold | Repository review, startup checks and UC1 documentation | Compose startup, Streamlit–FastAPI connectivity, Qdrant readiness; 6 tests passed |
| Company search | SEC catalog lookup and tests with fixed provider responses | 14 offline tests passed, including ambiguity and provider failures |
| CI | Workflow action and Ruff version pinning, formatting checks | 147 tests passed without provider credentials; Ruff and Compose checks passed; [GitHub push run](https://github.com/elizuk/IAIG/actions/runs/49119455027) succeeded |
| Financial health | Calculator integration into the shared snapshot, reporting-date and evidence checks | 154 offline tests passed; Ruff and Compose checks passed |
| Annual cash flow | Annual fact normalization, financial calculations and snapshot output | 175 tests passed; Ruff and Compose checks passed; live AAPL CLI inputs matched the FY2026 10-K |
| Annual P/E | Diluted EPS normalization, share-class and split checks, snapshot and CLI evidence | 188 offline tests passed. Ruff and Compose checks passed. Live AAPL close 338.65 USD divided by [FY2026 Item 8 diluted EPS](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) of 8.98 USD gave 37.71x on 2026-12-11. |
| Analysis context | Integrated annual performance, dated quality issues and evidence IDs | 190 offline tests passed. Ruff and Compose checks passed. Live AAPL CLI JSON round-tripped with 12 performance indicators and preserved price and split evidence. Three debt indicators lacked short-term borrowing data. |
| UC1 problem statement | Documented the target user, the proposed solution and the role of GenAI in [UC1](docs/uc1.md#user-problem-and-solution) | Documentation review only. No code or runtime behavior changed. |
| Dependency pins | Pinned direct backend and frontend requirements to the versions already used locally | Fresh Python 3.14 environments installed the pins. Backend suite: 190 passed. Ruff check, format check and `docker compose config --quiet` passed. Frontend resolved Streamlit 1.67.0 and requests 2.34.2. Docker images were not rebuilt. |
| Application logging | Shared log setup for FastAPI, the CLI and provider failures | Backend suite: 193 passed. New tests confirmed startup and Massive failure logs omit API keys. Ruff check, format check and `docker compose config --quiet` passed. Live log output from a Compose run was not checked. |
| Prompt and provider integration | Versioned templates, structured responses, limits and failure handling | 207 tests passed for the prompt checkpoint and 212 after structured output. Checked revisions, rendering, schema mismatch, timeout, refusal, incomplete responses, 4096 output tokens, medium reasoning and omitted temperature. |
| Model tracing and failure coverage | Secret-free metadata and fixed Responses API tests | 214 passed after latency, revision, token and timeout traces. 222 passed after rate limit, server, transport, JSON, empty response, top-level text, unknown provider and keyless startup coverage. Ruff and Compose checks passed at all four model checkpoints. No live OpenAI or LangSmith checks. |
| Fundamental stabilization | At the team's request, checked tool replay, schema enforcement, citation matching and diagnostic safety. Consolidated baseline, evaluation and progress documentation. | The default local environment used Python 3.13 and failed collection. With Python 3.14, 255 offline tests passed, including mocked multi-turn execution, unrelated evidence, missing inputs and P/E sources. Ruff lint, format and Compose configuration passed. TestClient health and CLI failure logs shared the format and omitted test credentials and contact details. No configured OpenAI key. Live execution remains open. |
| 10-K document processing | Reused the verified cover HTML for cited passages and tested section boundaries and deterministic chunking. Live review exposed page numbers in Amazon text, prompting a filter that preserves table values. | 271 offline tests passed. Ruff and Compose configuration passed. Inspected Items 1, 1A and 7 from live AAPL, MSFT and AMZN filings (48, 68 and 47 chunks). MSFT was a parser-only check because cover verification was unconfirmed. |
| 10-K indexing | Reproduced and fixed the reported Item 1A prose boundary error. Added OpenAI batching and versioned Qdrant ingestion. | 307 offline tests passed, including mocked embeddings, partial writes and safe retries. Ruff, Compose validation, build, health and log redaction passed. Docker Qdrant stored three fixture chunks, reused them with no second embedding call and switched versions after an edit. Temporary collections removed. No paid embedding calls. |
| Filing retrieval | Fixed quoted item references and added version-scoped dense search with citation checks. | 344 offline tests passed. Ruff, Compose validation, build, health and log redaction passed. Temporary Docker Qdrant collections confirmed ranking, isolation and stale-version rejection with fixed vectors. No paid calls or real relevance evaluation. |
| Fundamental live failure follow-up | Codex reproduced the uncited ninth fact offline, separated citation checks from parsing, revised the prompt and added safe provider diagnostics. | 357 offline tests passed, including partial results and validation logs. Ruff lint and format, Compose configuration, TestClient health and CLI log redaction passed. No post-fix live run. |

## Human corrections and limits

- The team corrected the initial agent proposal that treated horizon and risk tolerance as inputs. Users supply only a company name or ticker. Horizon and risk are report outputs.
- Long sessions sometimes drifted from UC1 or TEG priorities. The team restated scope, challenged design trade-offs and requested shorter documentation. Individual manual code edits have not been separately attributed.
- Windows cash-flow verification required UTF-8 output capture before comparing CLI data with the filing.
- Fixed responses support reproducible checks. They cannot establish live model behavior or semantic accuracy. The team must review evidence and confirm assessment requirements against the official brief.
- The team tested the agent-proposed retrieval on Apple’s FY2026 10-K with live embeddings (48 chunks, index reuse confirmed). In a ten-question review of the first 300 characters of each top-three result, relevant passages sometimes ranked second. Competitor descriptions scored 0.6075 without visible names, and unsupported questions about electric vehicles and Mars still returned matches. The team flagged the need to improve evidence selection and abstention. Review full passages across more filings before setting a cutoff, then test whether the agent withholds unsupported answers.
- Human testing exposed unclear errors for exhausted quota and an unavailable model. Despite 344 passing offline tests, both live AAPL runs with `gpt-6-luna` reached financial tools and failed final validation. The team traced the second failure to an uncited fact at `claims[8]` and requested stricter evidence handling while preserving supported results. The first cause remains unknown.
