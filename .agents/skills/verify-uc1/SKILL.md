---
name: verify-uc1
description: Verify changes to the UC1 company lookup, analysis workflow, or investment report before a pull request or demo.
---

# Verify UC1

1. Read `docs/uc1.md` and identify the acceptance criteria affected by the diff.
2. Run the relevant backend tests listed in `AGENTS.md`. For a lookup change, check a name and ticker that resolve to the same listing, plus an unknown or ambiguous input. For a report change, check one known figure and its source, plus a case with missing evidence.
3. If the change affects the UI-to-API path, exercise the affected path through Streamlit. Record the input, observed result, and any check the environment prevented.
