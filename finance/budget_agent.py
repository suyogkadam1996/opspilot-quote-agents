"""The finance team's agent: checks if a purchase fits the budget.

    python finance/budget_agent.py "What would 12 office chairs and 12 office desks cost?" --budget 5000

It belongs to another team, so it uses NOTHING from the opspilot folder: no code, no database, no
price list. It knows only the web address of the pricing agent, and a key.
"""

import argparse
import asyncio
import os
import sys
from decimal import Decimal
from urllib.parse import urlsplit

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.client.errors import A2AClientError
from a2a.helpers import get_data_parts, get_message_text, new_message, new_text_part
from a2a.types import Role, SendMessageRequest, TaskState


async def find_agent(http: httpx.AsyncClient, url: str, key: str):
    """Read the agent card and get ready to talk. Returns the card and a connection."""
    card = await A2ACardResolver(http, url).get_agent_card()
    # Never send our key to another address than the one we were told to trust.
    if any(urlsplit(i.url)[:2] != urlsplit(url)[:2] for i in card.supported_interfaces):
        raise RuntimeError("The agent card points to another website. Not asking.")
    http.headers["Authorization"] = f"Bearer {key}"
    return card, await create_client(card, ClientConfig(httpx_client=http, streaming=False))


async def send(client, text: str, task=None):
    """Send one sentence, as a new task or as the answer in a task that waits for us."""
    message = new_message([new_text_part(text)], role=Role.ROLE_USER,
                          task_id=task and task.id, context_id=task and task.context_id)
    async for event in client.send_message(SendMessageRequest(message=message)):
        task = event.task
    return task


async def ask_for_price(url: str, key: str, question: str, ask_person, http=None, say=print) -> dict:
    """Ask the pricing agent, answer its questions, and return the price as data."""
    async with http or httpx.AsyncClient(timeout=90) as http:
        card, client = await find_agent(http, url, key)
        say(f"Found:    {card.name}, which can: {', '.join(s.name for s in card.skills)}")
        text, task = question, None
        while True:
            say(f"Finance:  {text}")
            task = await send(client, text, task)
            reply = get_message_text(task.status.message)
            if task.status.state == TaskState.TASK_STATE_COMPLETED:
                return get_data_parts(task.artifacts[0].parts)[0]
            if task.status.state != TaskState.TASK_STATE_INPUT_REQUIRED:
                raise RuntimeError(reply)
            say("Pricer:   " + reply.replace("\n", "\n          "))
            text = ask_person()


def judge(price: dict, budget: Decimal) -> str:
    left = budget - Decimal(price["total"])
    if left >= 0:
        return f"YES, it fits. {left:,.2f} EUR of the budget is left."
    return f"NO. It costs {-left:,.2f} EUR too much."


def as_table(price: dict) -> str:
    # int(): A2A sends every number as a decimal number, so 12 arrives as 12.0.
    rows = [f"  {int(line['quantity']):>4} x {line['name']:<40}{Decimal(line['total']):>10,.2f} EUR"
            for line in price["lines"]]
    return "\n".join([*rows, f"  Total with delivery and VAT{Decimal(price['total']):>30,.2f} EUR"])


def main():
    parser = argparse.ArgumentParser(description="Does this purchase fit the budget?")
    parser.add_argument("question")
    parser.add_argument("--budget", type=Decimal, required=True, help="euros, including VAT")
    args = parser.parse_args()
    key = os.environ.get("PRICING_AGENT_KEY") or sys.exit(
        "No key. The sales team creates one:  python scripts/partners.py create finance")
    url = os.environ.get("PRICING_AGENT_URL", "http://localhost:8100")
    try:
        price = asyncio.run(ask_for_price(url, key, args.question, lambda: input("You:      ")))
    except (A2AClientError, httpx.HTTPError) as problem:
        text = str(problem)
        sys.exit("The pricing agent did not accept our key." if "401" in text else
                 f"Can't talk to the pricing agent. Is it running?  python scripts/pricing_agent.py\n({text})")
    except RuntimeError as problem:
        sys.exit(f"Pricer:   {problem}")
    print("\nPricer:\n" + as_table(price))
    print(f"\nBudget {args.budget:,.2f} EUR: {judge(price, args.budget)}")


if __name__ == "__main__":
    main()
