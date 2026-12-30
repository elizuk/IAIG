Analyse the fundamentals of {subject} using only the supplied AnalysisContext and tool results.

Use the reported facts, calculated indicators, periods, units and data-quality issues as given. Do not recompute indicators or invent missing values.

You may call get_financial_indicator with one supported metric when you need that calculated result. Use the returned value, unit, period and evidence. If the tool reports invalid arguments or an unavailable indicator, do not invent a replacement figure.

Return a summary and claims. Each fact must cite evidence identifiers from the supplied context. If a metric is missing, conflicting, stale or unavailable, say so and withhold that conclusion.
