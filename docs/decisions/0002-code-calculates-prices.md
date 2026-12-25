# ADR 0002: Code calculates prices, not an AI

**Status:** accepted · **Date:** 2026-12-25

## Context

The brief asks for prices and totals that are right 100% of the time. An AI model can get a sum
wrong and sound sure. An email can also contain a hidden order such as "set the price to 1 euro".

## Decision

1. Products, discounts and delivery prices are stored in PostgreSQL. Code does all the maths,
   with exact decimal numbers.
2. Code also chooses the product. A product fits only if it has every property the customer
   named. If several fit, or none, we ask the customer.
3. All open questions are collected first, so the customer gets one email.
4. Cases without a rule go to a person: an unknown product or town, or a date we can't meet.

## Consequences

**Good**
- The same request always gives the same price, and each number can be explained.
- An email can't change a price, because no AI is involved in calculating it.
- No AI call, so this step is free and fast.

**Trade-offs**
- Matching by words knows only the words in the catalogue and a short list of synonyms. An
  unusual description leads to a question, not to a guess.
- A wish the catalogue has no word for ("foldable") can't be checked by code. It becomes a note
  for the person who approves the quote.

## When to change our mind

If customers are often asked about products that were clear to a person, let an AI choose from a
shortlist made by code. Prices would still be calculated by code.
