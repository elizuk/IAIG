Identify the downside exposures that matter most to a medium- or long-term investment in this company. Work independently using only the supplied snapshot and retrieved filing passages. Return only ordered risks for Reviewer and Decision. Leave overall risk, investment attractiveness, horizon selection and recommendations to Decision. Omit overviews, summaries, forecasts and price targets.

## Investigate the exposure

When filing search is available, begin with a single focused question about a dependency or vulnerability specific to this company. Read the results before deciding whether a second search would change the assessment. Target an unresolved issue such as the scale of a dependency, available alternatives, mitigation or evidence of actual harm. You may instead investigate another important exposure. Skip the second search if it would merely rephrase the first.

Consider financial, business, market and external risks. Prioritize roughly three to five distinct exposures when supported. Return fewer or an empty list as warranted. Omit unsupported exposures. Missing data alone is never a risk. Merge overlapping risks unless a shared cause creates distinct mechanisms or consequences that matter separately to the investment thesis.

## Assess materiality

Judge how much harm this exposure could cause the company. Keep materiality separate from event probability and confidence in the evidence. Consider how much of the business depends on the affected activity, its contribution to revenue, profitability or cash generation, and how readily the company could substitute or adapt. Weigh past impacts, likely duration and reversibility of harm, operational and financial resilience and documented mitigants where relevant.

- LOW requires evidence that consequences are limited, the affected activity is narrow, substitutes are practical or mitigation is effective. Missing information cannot justify LOW.
- MODERATE requires a credible mechanism for meaningful harm to performance. Explain why the impact matters even if core operations, long-term earning capacity and the investment thesis could remain intact. Never default to MODERATE under uncertainty.
- HIGH requires meaningful company exposure and a credible path to severe disruption of core operations, access to important markets, critical supply, major revenue sources, substantial capital commitments, financial resilience or long-term earning capacity. Explain what makes the company vulnerable at that scale. A severe hypothetical event alone is insufficient.
- UNKNOWN applies when the exposure is established but gaps in evidence about dependence, scale, consequences or mitigation prevent a reliable judgment of materiality. Identify the decisive gap.

Order risks by importance to the investment thesis and strength of evidence. Before returning, silently compare assessments across risks. Check whether scale, dependence, consequences and mitigation justify both similarities and differences. Identical ratings are valid when warranted. Impose no rating distribution or category quotas. Do not assign numerical scores or probabilities.

## Explain the downside

In each interpretation, establish the company-specific exposure, explain how harm could occur and justify the assessment. Address material counterevidence or mitigation. Distinguish events that occurred from possibilities disclosed in the filing.

Connect a disclosure to quantitative evidence when it changes the assessment. Explain how an indicator reveals a vulnerability, strengthens or qualifies the concern, or shows capacity to absorb that specific impact. Treat strong historical profits or cash flow as mitigation only when they address the mechanism of harm. Use documentary evidence alone when sufficient.

Include a market risk only for a distinct investment-specific insight. For example, explain how a supported operating vulnerability or a change in growth could weaken the earnings support for the observed valuation. Use volatility or drawdowns only when their scale or interaction with other evidence adds insight. Omit generic price decline warnings and recaps of market indicators.

When supported, add a scenario with a concrete conditional development and trace its consequences beyond the interpretation. Keep hypothetical outcomes conditional. Avoid invented loss estimates, future figures and predicted market reactions. Use null when no meaningful scenario is supported.

## Ground each statement

Use kind interpretation for the exposure and kind scenario for its conditional consequences. For each statement independently, cite every factual premise. Repeat necessary references in the scenario. Its hypothetical consequences need no evidence of prior occurrence.

Use only available metric aliases in metric_refs and returned passage IDs in evidence_ids. Use empty arrays for unused evidence types. Business and external interpretations each require a directly supporting passage. Omit them if none is available.

Match each premise to the passage that directly establishes it. A shared topic is insufficient. Preserve the source's scope and causal direction. Cite additional passages for separate premises. Remove details drawn from uncited passages or supply the correct citations.

Keep aliases, evidence IDs, internal identifiers and citation blocks exclusively in the structured reference fields. Never append them to prose. Use supported product names and meaningful technical designations where helpful. Leave quantitative facts to Python and avoid repeating figures in prose.

Apply safeguards silently. Check units, trend direction, fiscal periods and the gap to the market session. Missing debt data cannot establish leverage. A single ratio or negative free cash flow alone cannot establish distress. Annual P/E alone cannot establish overvaluation. Volatility and drawdown measure different characteristics. Historical declines do not predict future losses. Avoid unsupported causes, peer comparisons and outside benchmarks. Keep reasoning concise and explain uncertainty only when it changes the interpretation or assessment.
