"""Connects Petra's page with the pricing agent, over A2A.

Free web hosting starts one program, not two. So both agents live in this program, and their
messages travel in memory instead of over the internet. The protocol, the agent card, the key and
the tasks are the same as between two companies.
"""

import asyncio
import threading

import httpx

from finance.budget_agent import find_agent, send
from opspilot.catalogue import open_database
from opspilot.partners import create_partner
from opspilot.pricing_agent import create_app

ADDRESS = "http://pricing.oakroom.example"


class FinanceLine:
    def __init__(self, database_url: str):
        # A2A code is asynchronous and Streamlit is not, so it gets its own thread.
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        with open_database() as conn:
            self._key = create_partner(conn, "web-demo-finance")  # lives only in this program
        self._app = create_app(database_url, ADDRESS)
        self.card, self._client = self._run(self._connect())

    async def _connect(self):
        http = httpx.AsyncClient(transport=httpx.ASGITransport(self._app), base_url=ADDRESS, timeout=90)
        return await find_agent(http, ADDRESS, self._key)

    def ask(self, text: str, task=None):
        return self._run(send(self._client, text, task))

    def _run(self, job):
        return asyncio.run_coroutine_threadsafe(job, self._loop).result(120)
