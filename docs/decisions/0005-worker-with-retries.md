# ADR 0005: A worker repeats failed steps and uses PostgreSQL as its queue

**Status:** accepted · **Date:** 2026-12-25

## Context

Saved progress means that nothing is lost, but a person still had to type "continue". Services
often fail for a short time only. Emails can arrive twice, and two programs could work on the same
request at the same moment.

## Decision

1. A worker program looks for due requests every 2 seconds. The `requests` table is the queue.
2. Temporary problems (AI, network, database) are tried again after 10, 30, 60, 300 and 900 seconds.
   After the sixth failure a person takes over. A mistake in our own code goes to a person at once,
   because repeating would not help.
3. An attempt is counted before the work starts, so a request that crashes the whole program can't
   do so forever.
4. A PostgreSQL advisory lock lets only one program work on a request. The lock disappears by itself
   if the program dies.
5. The same email is stored once, recognised by its Message-ID. Without one, the same text on the
   same day counts as the same email.

## Consequences

**Good**
- Short outages need no person, and more workers can be started when there is more work.
- No extra service such as Redis or RabbitMQ to run.

**Trade-offs**
- Looking every 2 seconds is slower than being told at once. For emails this is fine.
- After a longer outage, somebody has to continue the requests by hand.
- The lock belongs to one database connection. It does not work through a connection pooler that
  shares connections between programs.

## When to change our mind

With thousands of requests per minute, or many systems that must be told about new requests, use a
message queue.
