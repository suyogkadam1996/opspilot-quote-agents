# Architecture

![Architecture: people, interfaces, the orchestrator's steps, AI models and data](images/architecture.png)

The way of a request, from the email to the order, is in the [process flow](images/process-flow.png).

## Components

| File | Job |
|---|---|
| `opspilot/orchestrator.py` | The LangGraph route: which step comes next, saving, pausing, continuing |
| `opspilot/reader.py` | Email → checked list of needs. Removes products and towns that are not in the email |
| `opspilot/pricer.py` | Finds products, calculates prices, checks stock and dates. No AI |
| `opspilot/writer.py` | The email: AI for the friendly sentences, code for the facts. Order confirmations without AI |
| `opspilot/replies.py` | Sorts replies to a quote: accept, decline or other |
| `opspilot/book.py` | All SQL about requests, decisions, answers, the outbox, orders, retries and locks |
| `opspilot/ai.py` | The only place that talks to an AI, through Sentinel. Checks every answer's shape |
| `opspilot/pricing_agent.py`, `partners.py` | The A2A server and the keys of other teams |
| `opspilot/exam.py` | Marks the exam |
| `opspilot/gateway.py`, `setup.py` | Online only: start Sentinel, prepare the database |
| `finance/budget_agent.py` | The finance team's agent. It knows only an address and a key |
| `scripts/worker.py` | Does waiting work and repeats failed steps |
| `ui/app.py` | The web app for sales, the manager and finance |

## One request, step by step

```mermaid
sequenceDiagram
    participant C as Customer
    participant O as Orchestrator
    participant D as PostgreSQL
    participant S as Sentinel (AI)
    participant M as Sales manager
    C->>O: email
    O->>D: store it first
    O->>S: Reader: what do they need?
    S-->>O: products, date, town + the exact words
    O->>O: check the words against the email
    O->>D: save progress
    O->>D: Pricer: products, discounts, delivery price
    O->>O: calculate
    O->>S: Writer: opening and closing sentence
    O->>O: refuse numbers and promises, add the facts
    O->>D: save progress and pause
    Note over O,D: no program has to run while we wait
    M->>O: approve
    O->>D: decision, then outbox
    O-->>C: quote
    C->>O: "We accept"
    O->>S: Reply Reader: accept, decline or other?
    O->>O: check the words, the price and the last valid day
    O->>D: save the confirmation and pause
    M->>O: approve
    O->>D: outbox and order, in one transaction
    O-->>C: order confirmation
```

## When something breaks

| Problem | What happens |
|---|---|
| Sentinel or every AI is down | The request stops at that step. The worker tries again after 10, 30, 60, 300 and 900 seconds, then a person takes over |
| The AI's answer has the wrong shape | One more try with the reason, then as above |
| The Writer's AI is down or breaks a rule | Standard sentences; the quote is still correct |
| The program stops in the middle | The last finished step is saved, and the next worker goes on |
| Two programs take the same request | A database lock lets only one work on it |
| Sending is repeated after a crash | One outbox row per draft, so nothing is sent twice |
| The same email arrives twice | Recognised by its Message-ID |
| A mistake in our own code | Goes to a person at once, because repeating would not help |

## Security model

| Risk | Protection |
|---|---|
| An order for the AI hidden in an email | Sentinel's attack check. And even if one gets through: no AI decides a price, an approval or a next step |
| The AI invents a product, a town or a "yes" | It must copy the words that prove it, and code looks for them in the email |
| The AI promises something | Code refuses sentences with numbers, discounts and guarantees |
| An unapproved email | The outbox needs an approval of exactly that draft (foreign key) |
| Private details reach an AI provider | Sentinel hides emails and phone numbers before the call |
| A stranger answers for the customer | Only the customer's address may answer. A real mail service must also check that the address is genuine |
| Somebody uses the A2A server | One key per partner, stored only as a hash. This door can only calculate prices |
| Finance's key is sent to a wrong server | Its agent refuses a card that points to another website |
| Text from strangers in the web app | Always shown as plain text |
| Demo visitors see each other | Every visit has its own number, and old visits are deleted |

## Data

| Table | Content |
|---|---|
| `products`, `discounts`, `delivery_towns` | The shop's data, loaded from `data/shop/` |
| `requests` | One row per email, with status, attempts and next try |
| `checkpoints` and related | LangGraph's saved progress |
| `answers` | What customers answered |
| `decisions` | Who decided what about which draft, and when |
| `outbox` | Approved emails |
| `orders`, `order_lines` | Accepted quotes, with copies of names and prices |
| `partners`, `users` | Key hashes of other teams' agents, and people who may sign in |

## Design decisions

| Decision | Record |
|---|---|
| A fixed route with one worker per step | [0001](decisions/0001-fixed-route-with-ai-workers.md) |
| Code calculates prices, not an AI | [0002](decisions/0002-code-calculates-prices.md) |
| LangGraph saves the progress in PostgreSQL | [0003](decisions/0003-langgraph-orchestrator.md) |
| Nothing is sent without a person's approval | [0004](decisions/0004-approval-before-sending.md) |
| A worker repeats failed steps | [0005](decisions/0005-worker-with-retries.md) |
| Only a clear yes becomes an order | [0006](decisions/0006-order-only-after-a-clear-yes.md) |
| Other teams' agents use A2A | [0007](decisions/0007-a2a-for-other-teams.md) |
| An exam with unseen emails | [0008](decisions/0008-exam.md) |
| The web app and one office per visitor | [0009](decisions/0009-web-app-and-demo.md) |

## All known limitations

- Emails stop in the outbox. A real mail service needs its own protection against double sending.
- One delivery town per request. With two towns, the system asks instead of quoting.
- A company that offers to sell us something can be mistaken for a customer; the manager would see it.
- A wish the catalogue has no word for ("foldable") becomes a note for the manager.
- Emails are only written in English.
- Names and postal addresses are not hidden from the AI provider.
- A2A tasks are kept in memory, and partners have no limit on how often they ask.
- Stock is checked but not reduced; the shop's own system does that.
- The exam has 32 emails and 30 replies, written by the same author as the system.
- Direct dependencies are pinned, but the packages they install in turn are not.
