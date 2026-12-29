# Evaluation

This note defines the shared result format and the first reference cases. It does not freeze the Phase 10 dataset or record comparative scores.

## Shared output format

Every evaluated run, in any of the four UC1 variants, is stored as one JSON object:

| Field | Meaning |
| --- | --- |
| `case_id` | Stable id of the reference case |
| `mode` | `plain`, `single_agent`, `single_agent_rag` or `multi_agent_rag` |
| `subject` | Company name or ticker given to the run |
| `status` | `complete`, `partial`, `insufficient_data` or `error` |
| `model` | Model id, or `null` when no model ran |
| `prompt_revision` | Prompt revision used, or `null` |
| `latency_ms` | Wall-clock time of the run, when measured |
| `usage` | Token counts when the provider returned them |
| `horizon` | `medium-term`, `long-term`, `extended long-term` or `undetermined` |
| `risk` | `LOW`, `MODERATE`, `HIGH` or `UNKNOWN` |
| `attractiveness` | `FAVORABLE`, `WATCHLIST`, `UNFAVORABLE` or `INSUFFICIENT_DATA` |
| `claims` | Statements with `kind`, `evidence_ids` and `verification` |
| `unsupported_claims` | Claims marked `unverified` or otherwise lacking evidence |
| `sources` | Evidence ids, filing references or URLs cited by the run |
| `limitations` | Missing data, withheld conclusions and known method limits |

Current CLI modes map onto this format as follows. `--plain` fills `mode=plain` and leaves snapshot fields empty. `--fundamental` fills `mode=single_agent` from the fundamental finding and its claims. RAG and multi-agent modes are not implemented yet. A later exporter can populate the same fields without changing the comparison criteria in [UC1](uc1.md#evaluation).

Example:

```json
{
  "case_id": "aapl-fy2024-fixture",
  "mode": "single_agent",
  "subject": "AAPL",
  "status": "complete",
  "model": "gpt-6.2-sol",
  "prompt_revision": "uc1_system@v1+fundamental_analysis@v2",
  "latency_ms": null,
  "usage": null,
  "horizon": "undetermined",
  "risk": "UNKNOWN",
  "attractiveness": "INSUFFICIENT_DATA",
  "claims": [
    {
      "statement": "FY2024 revenue was 391035000000 USD.",
      "kind": "fact",
      "evidence_ids": ["ev_example"],
      "verification": "verified"
    }
  ],
  "unsupported_claims": [],
  "sources": ["0000320193-24-000123"],
  "limitations": ["Single-agent mode does not retrieve filing narrative."]
}
```

The example evidence id is illustrative. Real ids come from the run.

## First reference cases

These cases reuse inputs and figures already checked in the repository. They are the starting set, not the full evaluation sample.

| Case id | Input | What it checks | Reference |
| --- | --- | --- | --- |
| `aapl-name-and-ticker` | `Apple Inc.` and `AAPL` | Name and ticker resolve to the same listing | CIK `0000320193` |
| `unknown-zzzz` | `ZZZ_TEST` or `NoSuchTicker` | Unknown company is rejected | Lookup error |
| `ambiguous-alphabet` | `Alphabet` | Ambiguous name returns candidates | Share-class selection |
| `aapl-fy2024-fixture` | Recorded Apple FY2024 responses | Known revenue, income, cash flow and balance-sheet amounts | [Provider fixtures](../backend/tests/fixtures/README.md) |
| `missing-price` | Verified instrument with no usable close | Incomplete market data keeps supported facts and withholds valuation | Snapshot `issues` and unavailable `annual_pe` |

The FY2024 fixture reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD, from the [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm), Item 8. Later cases should add a loss-making company and a filing-narrative question, then freeze snapshots before any four-mode comparison.
