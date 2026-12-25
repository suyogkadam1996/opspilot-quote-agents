# ADR 0004: Nothing is sent without a person's approval

**Status:** accepted · **Date:** 2026-12-25

## Context

The brief allows 0 quotes without approval. A rule in the code can be forgotten in a later change.
The approval can also take days, and the program must not have to run all that time.

An AI makes the email more personal, but it could write a wrong price or a promise we can't keep.

## Decision

1. The route pauses after the Writer with LangGraph's `interrupt`. The pause is a saved row in
   PostgreSQL, so no program has to keep running.
2. The manager can approve, ask for a change, or reject. A change leads to a new draft, and each
   draft needs its own decision. Questions to customers need approval too.
3. The database enforces the rule as well: a row in `outbox` must point to an approval of exactly
   the same draft.
4. There is one outbox row per draft, so repeating the step after a crash can't send it twice.
5. The AI writes only the opening and closing sentences. Code writes products, prices, dates and
   questions, and rejects AI sentences that contain numbers or promises. Then standard sentences
   are used, and the manager sees a note.

## Consequences

**Good**
- An unapproved email is refused even if the code has a mistake.
- Every decision is stored with name, time and comment.
- Without an AI, customers still get a correct quote.

**Trade-offs**
- Questions wait for the manager too, which can slow down simple cases.
- The check for promises knows only certain words. The manager still has to read the email.
- On the command line, `--by` is only a name. The web app must take it from the signed-in user.
- Emails stop in the `outbox` table. A real mail service needs its own protection against double
  sending, for example a message key.

## When to change our mind

If almost all question emails are approved unchanged, send those without waiting. Quotes stay behind
the approval.
