"""Start the Pricer's door for agents of other teams (A2A) on port 8100.

    python scripts/pricing_agent.py
"""

import logging
import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.pricing_agent import create_app  # noqa: E402

PORT = 8100

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "httpx2", "a2a"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
database = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set. Rebuild the container.")
url = os.environ.get("PRICING_AGENT_URL", f"http://localhost:{PORT}")
print(f"Agent card: {url}/.well-known/agent-card.json")
uvicorn.run(create_app(database, url), port=PORT, log_level="warning")
