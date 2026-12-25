# ADR 0006: Only a clear yes becomes an order, and a person confirms it

**Status:** accepted · **Date:** 2026-12-25

## Context

Customers answer a quote in free text: "yes, please", "no, thanks", or "yes, but cheaper". An AI can
sort these replies, but an order that the customer never placed costs money and trust.

## Decision

1. An AI sorts each reply into accept, decline or other, and must copy the words that prove it. Code
   checks that these words are in the reply.
2. When in doubt, the result is "other", and a person answers. A reply that contains a question is
   never accepted automatically.
3. A yes counts only from the customer's address and until the quote's last valid day.
4. The order confirmation is written by code, without an AI. The manager sees the customer's words
   next to it and approves it. It can't be changed, only approved or rejected.
5. The confirmation and the order are saved in one database transaction. An order must point to the
   approved confirmation, and each request can have only one order.
6. The order stores copies of names and prices, so later price changes don't affect it.

## Consequences

**Good**
- No order without a customer's yes, a valid quote and a person's approval.
- There is never a confirmation without an order, or an order without a confirmation.

**Trade-offs**
- Some clear orders go to a person, for example "We accept. When will you call us?".
- A customer who wants a small change does not get a new quote automatically yet.
- Stock is not reduced. The shop's own system does that (see the customer brief).

## When to change our mind

If the test set shows that the sorting is reliable, small orders could be confirmed without waiting.
