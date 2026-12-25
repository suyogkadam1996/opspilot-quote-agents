# Development

## Set up

Open the repository in GitHub Codespaces. `.devcontainer/` installs Python 3.12, the libraries and
PostgreSQL. Add at least one of these as a Codespaces secret:

| Secret | Provider |
|---|---|
| `GROQ_API_KEY` | Groq |
| `GEMINI_API_KEY` or `LLM_API_KEY` | Gemini |

## Commands

```bash
bash scripts/start_sentinel.sh                    # the AI gateway; leave it running
python scripts/setup_database.py --demo           # tables, products, prices, demo accounts
streamlit run ui/app.py                           # the web app on port 8501

python scripts/quote.py new data/emails/hotel.txt # a new email arrives
python scripts/quote.py list                      # all requests
python scripts/quote.py show 1001                 # everything about one request
python scripts/quote.py approve 1001              # also: change 1001 "...", reject 1001 "..."
python scripts/quote.py answer 1001 FILE          # the customer answers
python scripts/quote.py continue 1001             # go on after a failure
python scripts/worker.py                          # do all waiting work, with retries

python scripts/partners.py create finance         # a key for another team's agent
python scripts/pricing_agent.py                   # the A2A door on port 8100
python finance/budget_agent.py "..." --budget 5000

python scripts/exam.py                            # round 1: 32 emails and 14 replies
python scripts/exam.py --round 2                  # round 2: 16 new replies
python -m pytest                                  # tests: need PostgreSQL, no AI key
```

Simulate a failure: add `--break reader`, `pricer`, `writer`, `sender` or `reply-reader` to
`quote.py new`, `continue`, `approve`, `change` or `answer`.

Change products or prices: edit the files in `data/shop/`, then run `setup_database.py` again.

## Put the app online

The app runs on Streamlit Community Cloud with a Neon database, both on free plans.

1. Create a Neon project and copy its connection string.
2. In Streamlit Community Cloud, create an app from this repository: branch `main`, main file
   `ui/app.py`, Python 3.12.
3. Add these secrets in the advanced settings:

   ```toml
   DATABASE_URL = "postgresql://..."
   GROQ_API_KEY = "..."
   LLM_API_KEY = "..."
   ```

At its first start the app creates its tables and demo accounts, downloads one exact version of
Sentinel, gives it its own database on the same server, and starts it. Later starts repeat this
safely. To use a newer Sentinel, change `VERSION` in `opspilot/gateway.py`.
