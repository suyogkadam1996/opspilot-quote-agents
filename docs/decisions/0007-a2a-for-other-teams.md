# ADR 0007: Other teams' agents use the Pricer through A2A

**Status:** accepted · **Date:** 2026-12-25

## Context

Finance asks the sales team for prices, because only sales knows the rules. Finance has its own
agent, built and changed by its own people. It should get the same prices without a copy of our
code or price list.

| Way | Good for | Why not here |
|---|---|---|
| Shared code or database | One team | Every change of ours could break finance |
| REST API | Fixed questions and answers | Asking back needs our own rules on top |
| MCP | Giving one agent tools to use | The other side is an agent that may ask back, not a tool |
| **A2A** | Agents of different teams | – |

## Decision

1. The Pricer gets an A2A 1.0 server with a public agent card and one skill, "Calculate a price".
2. It uses the same `calculate()` as customer emails, so there is one source of prices.
3. A question can be a sentence (our Reader reads it) or data (no AI needed).
4. If something is missing, the task waits with "input required", and the other agent answers in
   the same task.
5. Each partner has its own key. We store only a hash of it. Partners can't see each other's tasks.
6. This door can only calculate. It can't write quotes, send emails or create orders.

## Consequences

**Good**
- Finance needs only an address and a key, and can use any language or agent framework.
- Prices for finance and for customers can't differ.

**Trade-offs**
- Open tasks are kept in memory and are lost after a restart. The other agent must ask again.
- There is no limit yet on how often a partner may ask. Sentinel's daily budget limits the AI cost.
- A2A is young, and its library changes often. All A2A code on our side is in one file.

## When to change our mind

If partners only ever send fixed data and never need to answer a question, a REST API is simpler.
