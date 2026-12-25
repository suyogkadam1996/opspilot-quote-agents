# OpsPilot

Turns a customer's email into an approved quote, and the customer's "yes" into an order. AI workers read and write, code calculates every price, and nothing is sent before a person approves it.

Built for **OakRoom Furniture**, a fictional shop that sells to hotels, cafés and offices. All customers and prices are made up; the AI models and measurements are real.

## Try it in 1 minute

**[Open the live demo](https://opspilot-quotes.streamlit.app/)**: no sign-up. If the app is asleep, click the button to wake it up; that can take a minute or two.

1. Click **Sign in as Tom** (sales), then **🏨 A hotel**. An email arrives, and you see what each worker did.
2. **Sign out**, click **Sign in as Nina** (sales manager), read the quote and approve it.
3. Back as **Tom**, answer for the customer: **👍 Yes**, or **🤔 Yes, but…**.
4. As **Petra** (finance), ask the pricing agent if 12 desks fit the budget. Two agents talk over A2A.

## What it does

- **Reads free-text emails** and turns them into a checked list: products, quantities, date, town.
- **Asks instead of guessing** when something is missing, with all questions in one email.
- **Calculates prices in code**, never with an AI: discounts, stock, delivery, VAT.
- **Waits for a person** before every email, for minutes or for days. The database refuses anything unapproved.
- **Survives failures:** progress is saved after every step, and a worker tries again by itself.
- **Turns only a clear "yes" into an order.** "Yes, but cheaper" goes to a person.
- **Works with other teams' agents** through the A2A protocol, with one price list for everybody.

## How it works

![Process flow: from the customer's email through reading, pricing, writing and approval to the order](docs/images/process-flow.png)

1. A customer's email is stored first. The Reader finds what they need; complaints and attacks go to a person.
2. The Pricer finds the products and calculates the price. The Writer prepares a quote, or questions if details are missing.
3. The sales manager approves, asks for a change, or rejects. Only then is the email sent, exactly once.
4. If we asked something, the answer goes back to the Reader together with the first email.
5. A clear yes to the quote leads to an order confirmation, which needs one more approval.

## Architecture

![Architecture: people, interfaces, the orchestrator's steps, AI models and data](docs/images/architecture.png)

A LangGraph route leads the workers and saves its state in PostgreSQL after each step. All AI calls go through [Sentinel](https://github.com/suyogkadam1996/sentinel-llm-gateway), a gateway that hides private details, refuses attacks and switches to a backup model. Components, a step-by-step sequence and the security model are in [docs/architecture.md](docs/architecture.md).

## Results

Measured with a real AI on emails and replies that were written before the first run, against the targets in the [customer brief](docs/customer-brief.md):

| Metric | Target | Result |
|---|---|---|
| Details read correctly | ≥ 95% | **98%** (129 of 132) |
| Missing details noticed | ≥ 95% | **8 of 8** |
| Wrong quotes on the manager's desk | 0 | **0** in 32 emails |
| Replies wrongly taken as an order | 0 | 1 of 14 in the first run; **0 of 16** new replies after a fix |
| Email to finished draft | < 2 minutes | **1.5 seconds** for the slowest of 5 |

The exam is small, so it can show big problems, not rare ones. The mistakes are explained in [ADR 0008](docs/decisions/0008-exam.md). More than 200 automated tests run on every push.

## Key design decisions

- **The route is fixed in code; AI works only inside the steps.** The same email always takes the same path, so it can be tested. ([ADR 0001](docs/decisions/0001-fixed-route-with-ai-workers.md))
- **No AI touches a price.** A trick email can ask for one euro per desk, but there is no AI step that could give it. ([ADR 0002](docs/decisions/0002-code-calculates-prices.md))
- **The approval rule is in the database, not only in the code.** An email without an approval of exactly that draft can't be stored. ([ADR 0004](docs/decisions/0004-approval-before-sending.md))
- **PostgreSQL is also the queue.** Retries and locks need no extra service. ([ADR 0005](docs/decisions/0005-worker-with-retries.md))
- **A2A for other teams, instead of shared code or a fixed API,** because their agent may be asked something back. ([ADR 0007](docs/decisions/0007-a2a-for-other-teams.md))
- **Dangerous mistakes are counted separately.** Asking once too often costs a minute; a wrong order costs money. ([ADR 0008](docs/decisions/0008-exam.md))

All nine decision records, with their trade-offs, are in [docs/decisions](docs/decisions).

## Tech stack

Python 3.12 · LangGraph · A2A protocol · PostgreSQL · Pydantic · Streamlit · Groq and Google Gemini · GitHub Actions · Neon and Streamlit Community Cloud

## Run it yourself

Open the repository in GitHub Codespaces and add `GROQ_API_KEY` or `GEMINI_API_KEY` as a secret. Then:

```bash
bash scripts/start_sentinel.sh             # terminal 1: the AI gateway
python scripts/setup_database.py --demo    # terminal 2
streamlit run ui/app.py
```

The command line, the worker, the A2A server, the exam and going online: [docs/development.md](docs/development.md).

## Repository layout

```
opspilot/    the orchestrator and its workers, the A2A server, the exam
finance/     another team's agent; uses nothing from opspilot/
ui/          the web app
db/          database tables
data/        products and prices, example emails, exam questions and results
scripts/     command line, worker, A2A server, exam
tests/       a pretend AI, real PostgreSQL
docs/        architecture, development guide, customer brief, decisions
```

## Limitations

- No real emails are sent or received: they stop in an outbox table.
- One delivery town per request, and emails only in English.
- "Yes, but 45 chairs" goes to a person instead of leading to a new quote.
- The product search knows the catalogue's words and a few synonyms. An unusual description leads to a question.
