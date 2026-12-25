# ADR 0003: LangGraph runs the route and saves progress in PostgreSQL

**Status:** accepted · **Date:** 2026-12-25

## Context

Until now a script called the Reader and then the Pricer. If the Pricer failed, the Reader's work
was gone and the email had to be read again. Soon the route must also wait for a person, for hours
or days, and a program can't stay open that long.

## Decision

1. The route is a LangGraph graph with one node per worker.
2. LangGraph's PostgreSQL checkpointer saves the progress after each step, before the next worker
   starts. After a failure the route continues from the step that failed.
3. Every email is written to our own `requests` table before any worker starts.
4. Only plain data is saved, not Python objects, so old progress stays readable.
5. Workers are passed in from outside. Tests and fire drills can replace one worker without
   touching the route.

## Consequences

**Good**
- No request is lost when an AI, a worker or the whole program stops.
- Finished steps are not repeated, which saves AI calls.
- The route is one short function that can be read like a map.

**Trade-offs**
- LangGraph brings 27 more packages and its own database tables.
- A step that stops halfway runs again from its beginning. This is harmless for reading and pricing.
  Sending an email will need its own protection against being done twice.
- A changed route or data shape must still understand requests that are in progress.
- Customer emails are now stored in the database, so a rule for deleting old ones is needed before
  real use.

## Alternatives

- **Our own status column and a loop:** enough for two steps, but we would rebuild pausing and
  resuming ourselves.
- **Temporal or AWS Step Functions:** stronger for very large or very long processes, but one more
  service to run.
