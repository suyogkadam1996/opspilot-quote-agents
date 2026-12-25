"""Tests for the A2A door. The finance agent talks to the real server, without a network."""

import ast
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_message_text, new_data_part, new_message, new_text_part
from a2a.types import GetTaskRequest, Role, SendMessageRequest, TaskState

from finance.budget_agent import as_table, ask_for_price, judge
from opspilot.ai import AIUnavailable, MessageRefused
from opspilot.partners import create_partner, disable_partner
from opspilot.pricing_agent import PricingAgent, agent_card, create_app
from opspilot.reader import Item, Needs, Reading

TODAY = date(2026, 12, 25)
URL = "http://pricing.example"
QUESTION = "What would 12 office chairs and 12 office desks cost, by 1 March?"


class PretendReader:
    """Finds the town only when the text contains it, like the real one."""

    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, text, today, questions):
        self.calls.append((text, questions))
        if self.fail:
            raise self.fail
        town = "Hamburg" if "Hamburg" in text else None
        return Reading(
            Needs(is_quote_request=True, deliver_by=date(2027, 3, 1), delivery_town=town, items=[
                Item(product="office chair", quantity=12, quote="12 office chairs"),
                Item(product="office desk", quantity=12, quote="12 office desks")]),
            missing=[] if town else ["To which town should we deliver?"])


@pytest.fixture
def reader():
    return PretendReader()


@pytest.fixture
def key(database):
    key = create_partner(database, "finance")
    database.commit()
    return key


@pytest.fixture
def internet(database_url, reader):
    """Every web address leads to our server."""
    app = create_app(database_url, URL, PricingAgent(database_url, reader, lambda: TODAY))
    return lambda **more: httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=URL, **more)


def finance(internet, key, question, answers=()):
    said = []
    answers = iter(answers)
    price = asyncio.run(ask_for_price(
        URL, key, question, lambda: next(answers), internet(), said.append))
    return price, said


def send(internet, key, *parts, task=None):
    """One message, without the finance agent."""
    async def go():
        async with internet(headers={"Authorization": f"Bearer {key}"}) as http:
            client = await create_client(agent_card(URL), ClientConfig(httpx_client=http, streaming=False))
            message = new_message(list(parts), role=Role.ROLE_USER, task_id=task and task.id,
                                  context_id=task and task.context_id)
            async for event in client.send_message(SendMessageRequest(message=message)):
                result = event.task
            return result
    return asyncio.run(go())


def test_finance_gets_the_price(internet, key):
    price, said = finance(internet, key, QUESTION + " To Hamburg.")
    # 12 x 149 - 5% = 1698.60, 12 x 199 - 5% = 2268.60, delivery 190, VAT 19%
    assert (price["net"], price["vat"], price["total"]) == ("4157.20", "789.87", "4947.07")
    assert "OakRoom Pricing Agent" in said[0]
    assert "  12 x Black office chair" in as_table(price)
    assert judge(price, Decimal(5000)) == "YES, it fits. 52.93 EUR of the budget is left."
    assert judge(price, Decimal(4900)) == "NO. It costs 47.07 EUR too much."


def test_missing_town_is_asked_in_the_same_task(internet, key, reader):
    price, said = finance(internet, key, QUESTION, ["Hamburg"])
    assert price["total"] == "4947.07"
    assert "Pricer:   To which town should we deliver?" in said
    text, questions = reader.calls[1]
    assert text == f"{QUESTION}\n\nHamburg" and questions == ["To which town should we deliver?"]


def test_question_as_data_needs_no_ai(internet, key, reader):
    task = send(internet, key, new_data_part({
        "items": [{"product": "office chair", "quantity": 12}, {"product": "office desk", "quantity": 12}],
        "delivery_town": "Hamburg", "deliver_by": "2027-03-01"}))
    assert task.status.state == TaskState.TASK_STATE_COMPLETED
    assert "Total: 4,947.07 EUR" in task.artifacts[0].parts[0].text
    assert reader.calls == []


@pytest.mark.parametrize("data, text", [
    ({"items": []}, "items"),
    ({"items": [{"product": "chair", "quantity": -5}]}, "items.0.quantity"),
    ({"items": [{"product": "swimming pool", "quantity": 1}], "delivery_town": "Hamburg",
      "deliver_by": "2027-03-01"}, "Not in our catalogue"),
])
def test_unusable_data_is_rejected_with_a_reason(internet, key, data, text):
    task = send(internet, key, new_data_part(data))
    assert task.status.state == TaskState.TASK_STATE_REJECTED
    assert text in get_message_text(task.status.message)


@pytest.mark.parametrize("problem, state", [
    (AIUnavailable("secret internal detail"), TaskState.TASK_STATE_FAILED),
    (MessageRefused("which rule"), TaskState.TASK_STATE_REJECTED)])
def test_problems_do_not_leak_details(internet, key, reader, problem, state):
    reader.fail = problem
    task = send(internet, key, new_text_part("hello"))
    assert task.status.state == state
    assert str(problem) not in get_message_text(task.status.message)


def test_very_long_question_never_reaches_the_ai(internet, key, reader):
    task = send(internet, key, new_text_part("chair " * 1000))
    assert task.status.state == TaskState.TASK_STATE_REJECTED and reader.calls == []


def test_card_is_public_but_asking_needs_a_key(internet, key, database):
    async def codes(*keys):
        async with internet() as http:
            card = await http.get("/.well-known/agent-card.json")
            asked = [await http.post("/a2a", json={}, headers=k and {"Authorization": f"Bearer {k}"})
                     for k in keys]
            return [card.status_code, *(r.status_code for r in asked)]

    assert asyncio.run(codes(None, "wrong")) == [200, 401, 401]
    disable_partner(database, "finance")
    database.commit()
    assert asyncio.run(codes(key)) == [200, 401]


def test_partners_cannot_see_each_others_tasks(internet, key, database):
    task = send(internet, key, new_text_part(QUESTION))
    other = create_partner(database, "marketing")
    database.commit()

    async def look(with_key):
        async with internet(headers={"Authorization": f"Bearer {with_key}"}) as http:
            client = await create_client(agent_card(URL), ClientConfig(httpx_client=http, streaming=False))
            return await client.get_task(GetTaskRequest(id=task.id))

    assert asyncio.run(look(key)).id == task.id
    with pytest.raises(Exception, match="(?i)not found"):
        asyncio.run(look(other))


def test_only_a_scrambled_key_is_stored(database, key):
    assert key not in str(database.execute("SELECT * FROM partners").fetchall())


def test_finance_does_not_send_its_key_to_another_website(database_url, reader, key):
    app = create_app(database_url, "http://evil.example", PricingAgent(database_url, reader))
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app))
    with pytest.raises(RuntimeError, match="another website"):
        asyncio.run(ask_for_price(URL, key, QUESTION, input, http, lambda text: None))


def test_finance_agent_uses_nothing_from_our_team():
    code = (Path(__file__).parent.parent / "finance" / "budget_agent.py").read_text(encoding="utf-8")
    imported = {getattr(node, "module", None) or name.name for node in ast.walk(ast.parse(code))
                if isinstance(node, (ast.Import, ast.ImportFrom)) for name in node.names}
    assert not any(name.startswith("opspilot") for name in imported)
