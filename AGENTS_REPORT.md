# Our Experience with Coding Agents

## Tools and configuration

We used OpenAI Codex to work on the IAIG repository. We also used ChatGPT to plan tasks, discuss technical options and review proposed solutions. These tools helped us develop the application. The Fundamental Agent inside IAIG has a different job. It analyses a company using financial data and, optionally, passages from its annual report.

We put our shared instructions in [AGENTS.md](AGENTS.md) so we could refer Codex to the same project scope, design decisions and checks across sessions. The [verify-uc1 skill](.agents/skills/verify-uc1/SKILL.md) in `.agents` gives more specific guidance, such as checking a known figure against its source and trying a case with missing evidence.

We also have a [CLAUDE.md](CLAUDE.md) file that points to the shared instructions and [rules in .claude](.claude/rules/provider-tests.md) for testing external services with fixed responses. We haven’t confirmed whether anyone on the team used Claude Code.

## How we used coding agents

We usually started by discussing what we needed for the course project, which technologies to use and how a feature would fit into the application. We then gave Codex a smaller task with examples of the expected behaviour, tests to run and a clear stopping point.

For example, we split the work on retrieval into reading annual reports, indexing passages, searching them and finally letting the Fundamental Agent decide what to search for. This gave us a chance to inspect the passages ourselves before asking a model to use them in an answer.

We asked Codex to implement features, connect external services, write tests, investigate failures and update documentation. We reviewed the changes, ran checks and tried real examples. Sometimes our next task was to simplify or correct the previous solution before moving on.

## What worked well

Codex was particularly helpful with the repetitive work involved in testing external APIs. For company lookup, we could use saved responses from the US Securities and Exchange Commission (SEC) to check that “Apple Inc.” and “AAPL” led to the same listing. We could also test ambiguous names and service failures without depending on a live service.

It was useful to be able to give Codex a specific failure and ask it to reproduce it. For instance, when we found page numbers mixed into the text of Amazon’s annual report, we could ask for a filter and check that it still kept numbers from financial tables.

We found that more detailed instructions could make the analysis more precise, but the effect on token use depended on how the model handled each task. In our [Market comparison](docs/evaluation.md#standalone-market-agent), the model explained relationships between figures more clearly and repeated fewer definitions. Input tokens rose 15.1%, yet total tokens fell 1.3%. In our [Risk comparison](docs/evaluation.md#standalone-risk-agent), the model explained materiality more clearly and returned 13 risks instead of 17. Output excluding reasoning fell 10.2%, but reasoning tokens rose 20.7% and total tokens rose 7.4%.

We changed the wording and structure together, so prompt length alone tells us little. We judge a prompt by how useful the analysis is, how well the cited evidence supports it, what it costs to run and how much context the next agents need to read.

## Problems and limitations

During longer sessions, Codex sometimes lost sight of the original project goal. One early proposal asked users for their investment horizon and risk tolerance. Our [use case](docs/uc1.md) requires just a company name or ticker. The application should suggest a horizon and assess the investment’s risk. We had to restate that distinction and remind Codex of earlier design decisions and the TEG assessment criteria.

We also had to question whether extra features and layers of code were worth maintaining for our prototype. When we asked Codex to simplify the language model integration, it improved tool handling and evidence checks while reducing the application code by about 200 lines. Documentation had a similar problem. We repeatedly asked for shorter explanations because the same details appeared in several files. Even this report had grown into a long table of development milestones.

One surprise came after **344 automated tests passed**. Our first two live Apple runs with GPT-6 Luna both failed when the application checked the structure of the final answer. We investigated the second run and found that a single fact with no evidence identifier caused the entire analysis to be discarded. We never established the cause of the first failure. Our simulated model responses had missed a case that mattered in practice.

The error messages made diagnosis harder. Exhausted API quota looked like a temporary rate limit, an unavailable model produced a generic provider error and a validation failure gave us little indication of what went wrong. After our investigation, we asked Codex to distinguish these errors and log the affected fields and error types without exposing model responses or credentials.

A later Apple run kept four verified facts but withheld the summary. We checked the annual price-to-earnings ratio ourselves. Dividing the closing price of $339.98 by diluted earnings of $8.98 per share gave about 37.86, just as the model reported. The verifier had read the price date `2026-12-30` as three financial values, `2026`, `-12` and `-30`. A safeguard we had introduced to catch hallucinations had rejected correct information.

We had asked the model to copy exact figures into sentences so the generated code could extract and check them. That gave us awkward results like `15.05979656911627951682161471%` revenue growth. After we fixed the date problem, [another live run](docs/evaluation.md#preliminary-aapl-agent-run) raised two more questions. In offline replays, the verifier treated the multiplier in a margin formula as a reported amount and rejected a correct P/E when we included the stock-split check as evidence.

## Human corrections and limits

We tested the proposed search with [ten questions about Apple’s annual report](docs/evaluation.md#preliminary-aapl-retrieval-experiment). Sometimes a better passage ranked second. A result about competition sounded relevant, but we couldn’t see any competitor names in the excerpts. Even questions about manufacturing electric vehicles and colonizing Mars returned matches. We still need to evaluate how well the agent selects evidence and whether it declines to answer when the passages are insufficient.

We asked Codex to keep supported facts when another claim lacked evidence. Python already had the values and sources, so it could show `15.06%` while keeping the exact value. When we reviewed [rejected answers](docs/evaluation.md#offline-replay-of-analytical-verification) and reconsidered the fixes proposed by coding agents, we saw how easily exceptions for individual examples could pile up. We went back to the purpose of the check. Python can verify the figures it calculates and check references. Flagging amounts in model prose for review keeps the code simpler and leaves the meaning of each claim for a separate assessment.

In our [next Apple test](docs/evaluation.md#preliminary-aapl-reliability-check), we recalculated all 14 financial facts and found them correct. Yet the generated checks treated a genuine gap in the debt data and its explanation as unsupported claims. In the retrieval run, asking for just one tool call too many stopped the whole analysis. Our automated tests had passed without anticipating either problem. We asked Codex to report the missing input once and run the permitted calls even when the model asks for too many.

When we [repeated the test](docs/evaluation.md#second-aapl-reliability-check), the searches ran. We checked the cited passages and found that the verifier had rejected a correct fiscal year because it only looked for years in financial metrics. Reading the filing helped us see where the safeguard itself needed correcting.

All 407 tests passed when Codex added the [comparison runner](docs/evaluation.md). Reading the live answers ourselves showed us what the tests missed. The model sometimes copied just a metric name instead of a long identifier, leaving 60 references unresolved. All twelve plain answers refused to assess the company. We reread the prompts and realised we had asked for evidence while sending only a ticker.

We asked Codex to give the model short labels and the plain baseline its own prompts. When we repeated the experiment, both problems disappeared. Python checked the figures against the snapshots, but a model could still call slower growth an acceleration. We used AI to help inspect the answers and flag possible mistakes. An independent human review is still due.

We had to decide how much more time to spend on these two parts of the project. We kept the examples for testing the future Reviewer and froze the Fundamental Agent and annual report search so we could start work on the other agents.
