---
paths:
  - "backend/app/tools/**/*.py"
  - "backend/tests/**/*.py"
---

# Tests for external data providers

- Use fixed provider responses for automated tests of parsing and error handling. Keep live requests separate from the default test suite.
- When changing a provider, cover the relevant failure in addition to the successful response. Examples include a timeout, invalid data, or an unknown ticker.
