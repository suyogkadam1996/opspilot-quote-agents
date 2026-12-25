# OpsPilot

Turns a customer's email into a finished quote: it reads the request, calculates the price,
writes the quote, and waits for a person to approve it. Built for OakRoom Furniture, a
fictional shop that sells furniture to hotels, cafés and offices.

> In development. Working today: the Reader, which turns an email into a
> checked list of needs, the Pricer, which calculates the price from the catalogue, the
> Writer, which prepares the email, and the Orchestrator, which leads them and waits for approval.

## What works now

- Finds products, quantities, delivery date and place in a free-text email
- Asks for missing details instead of guessing
- Removes products whose words are not in the email
- Calculates discounts, delivery and tax in code, never with an AI
- Checks stock and the delivery date
- Continues after a failure from the step that failed, without repeating finished work
- Writes the email: AI for the friendly sentences, code for every fact
- Sends nothing before a person approves it; the database enforces this too
- Takes in the customer's answer and goes on from there
- Tries again by itself after an outage, and gives up to a person after six failures
- Recognises an email that arrives twice
- Turns a clear "yes" into an order, after a person confirms it
- Lets other teams' agents ask for prices through A2A, with their own key
- Hands complaints and suspicious emails to a person
- Sends every AI call through the [Sentinel gateway](https://github.com/suyogkadam1996/sentinel-llm-gateway)

## Results

Measured with a real AI on 32 emails and 14 replies written before the first run:

| | Result | Goal |
|---|---|---|
| Details read correctly | 98% (129 of 132) | at least 95% |
| Missing details noticed | 8 of 8 | at least 95% |
| Wrong quotes on the manager's desk | 0 | 0 |
| Replies wrongly taken as an order | 1 of 14 in the first run; 0 of 16 new replies after a fix | 0 |

The mistakes and what we did about them: [Decision 0008](docs/decisions/0008-exam.md).

## Run it yourself

Open the repository in GitHub Codespaces with a `GROQ_API_KEY` or `GEMINI_API_KEY` secret.

```bash
bash scripts/start_sentinel.sh                       # terminal 1: the AI gateway
python scripts/setup_database.py --demo              # terminal 2: products, prices, demo accounts
streamlit run ui/app.py                              # the web app on port 8501
python scripts/quote.py new data/emails/hotel.txt    # a new email arrives
python scripts/quote.py approve 1001                 # the manager approves the draft
python scripts/quote.py answer 1001 data/emails/hotel_yes.txt   # the customer says yes
python scripts/quote.py list                         # all requests
python scripts/worker.py                             # does all waiting work by itself
python scripts/partners.py create finance            # a key for another team's agent
python scripts/pricing_agent.py                      # the Pricer's A2A door on port 8100
python finance/budget_agent.py "What would 12 office chairs cost, in Hamburg by 1 March?" --budget 2500
python scripts/exam.py                               # measure how often it is right (10 minutes)
python -m pytest                                     # tests (need PostgreSQL, no AI key)
```

## Documents

- [Development](docs/development.md): set-up, all commands, and how to put the app online
- [Customer brief](docs/customer-brief.md): the problem and how success is measured
- [Decision 0001](docs/decisions/0001-fixed-route-with-ai-workers.md): a fixed route with one worker per step
- [Decision 0002](docs/decisions/0002-code-calculates-prices.md): code calculates prices, not an AI
- [Decision 0003](docs/decisions/0003-langgraph-orchestrator.md): LangGraph saves the progress after every step
- [Decision 0004](docs/decisions/0004-approval-before-sending.md): nothing is sent without a person's approval
- [Decision 0005](docs/decisions/0005-worker-with-retries.md): a worker repeats failed steps, with PostgreSQL as its queue
- [Decision 0006](docs/decisions/0006-order-only-after-a-clear-yes.md): only a clear yes becomes an order, and a person confirms it
- [Decision 0007](docs/decisions/0007-a2a-for-other-teams.md): other teams' agents use the Pricer through A2A
- [Decision 0008](docs/decisions/0008-exam.md): an exam with unseen emails, marked by code
- [Decision 0009](docs/decisions/0009-web-app-and-demo.md): the web app, and one private office per visitor
