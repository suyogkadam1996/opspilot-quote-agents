# ADR 0001: A fixed route with one worker per step

**Status:** accepted · **Date:** 2026-12-25

## Context

A quote always needs the same steps: read the email, calculate the price, write the quote,
get approval, send it. Some steps need language skills, which an AI has. Others need exact
numbers, where an AI can be wrong and sound sure.

There are two common ways to organise several AI workers:

- **A leading AI decides** which worker goes next. Flexible, but the route can differ each
  time, and every decision is one more AI call.
- **The route is fixed in code**, and AI is used inside the steps that need it.

## Decision

1. The route is fixed in code. An orchestrator runs it: it starts each worker, saves the
   progress, and decides what happens after a problem.
2. We will use LangGraph for the orchestrator. It can save the state after each step and
   pause for a person, for hours or days.
3. AI reads and writes text. Code does everything that must be exact: prices, discounts,
   dates, and the check for missing details.
4. A person approves every quote. No path leads to "send" without that step.
5. All AI calls go through the Sentinel gateway, which adds backup models, cost limits,
   privacy protection and attack checks.

## Consequences

**Good**
- The same email takes the same route, so it can be tested and explained.
- An attack hidden in an email can't change a price or skip the approval, because no AI
  decides those.
- Few AI calls per quote.

**Trade-offs**
- A new kind of request needs a code change.
- LangGraph is one more library to learn and keep up to date.
- Sentinel must be running. If it is down, requests wait.

## When to change our mind

If requests become so different that no fixed route fits most of them.
