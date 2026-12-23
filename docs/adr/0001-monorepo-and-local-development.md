# 0001 — Native applications and Compose PostgreSQL

Accepted for [RKI-2](https://linear.app/rkive15/issue/RKI-2).
See the [architecture baseline](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363).

## Context

Three independently built applications share contracts and domain code.
Local development must work without provider accounts.

## Decision

Keep one repository. Make wraps pnpm for web and the generated client,
uv for API, worker and shared Python packages, and Compose for PostgreSQL.
Run applications natively for fast reloads and debugging. Build separate
Python service images to check deployment packaging.

## Alternatives and consequences

Running every service in Compose reduces host tool requirements but adds
file watching and debugger configuration. Native processes require pinned
runtimes, locked installs and explicit shutdown handling. Make keeps the
entry point small but requires explicit CI dependency selection.

Revisit full container development if host differences repeatedly break
onboarding. Consider a build scheduler if shared changes make CI too slow.
