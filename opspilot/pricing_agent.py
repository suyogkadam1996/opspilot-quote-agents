"""The Pricer's door for agents of other teams, using the A2A protocol.

A2A (Agent2Agent) is a common language for agents that were built by different teams.
  1. DISCOVER  The other agent reads our "agent card", a public page that says what we can do:
               /.well-known/agent-card.json
  2. ASK       It sends a question, as a sentence or as data. That starts a "task".
  3. TALK      Is something missing? The task waits ("input required") and the other agent answers.
  4. RESULT    The task ends with an "artifact": the price, as text for people and data for programs.

The door leads to the SAME Pricer as customer emails, so everybody gets the same price.
It can only calculate. It can't write quotes, send emails or create orders.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import date

import psycopg
from a2a.helpers import (
    get_data_parts,
    get_message_text,
    new_data_part,
    new_task_from_user_message,
    new_text_part,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    HTTPAuthSecurityScheme,
    Role,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    AuthenticationError,
    SimpleUser,
)
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.responses import JSONResponse

from .ai import AIUnavailable, MessageRefused, connect
from .catalogue import load_catalogue
from .partners import find_partner
from .pricer import Price, calculate
from .reader import Item, Needs, Reading, read_email

log = logging.getLogger("opspilot.pricing_agent")

MAX_LETTERS = 4000


class AskedItem(BaseModel):
    product: str = Field(min_length=1, max_length=200)
    quantity: int = Field(gt=0, le=100_000)
    details: str | None = Field(default=None, max_length=200)


class PriceRequest(BaseModel):
    """The question as data. No AI is needed to read it."""

    items: list[AskedItem] = Field(min_length=1, max_length=50)
    deliver_by: date | None = None
    delivery_town: str | None = Field(default=None, max_length=100)


def agent_card(url: str) -> AgentCard:
    """What other agents can read about us before they ask."""
    return AgentCard(
        name="OakRoom Pricing Agent",
        description="Calculates prices for OakRoom furniture: discounts, delivery and VAT.",
        version="1.0.0",
        provider=AgentProvider(organization="OakRoom Furniture, sales team", url=url),
        supported_interfaces=[AgentInterface(
            url=f"{url}/a2a", protocol_binding="JSONRPC", protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["text/plain", "application/json"],
        security_schemes={"key": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(
            scheme="bearer", description="Ask the sales team for a key."))},
        security_requirements=[SecurityRequirement(schemes={"key": StringList()})],
        skills=[AgentSkill(
            id="calculate-price",
            name="Calculate a price",
            description="Needs products with quantities, a delivery town and a delivery date. "
                        "Asks back if something is missing. The result is not an offer to a customer.",
            tags=["price", "furniture", "quote"],
            examples=["What would 12 office chairs cost, delivered to Hamburg by 1 March?",
                      '{"items": [{"product": "office chair", "quantity": 12}], '
                      '"delivery_town": "Hamburg", "deliver_by": "2027-03-01"}'])],
    )


class PricingAgent(AgentExecutor):
    """Answers one message of a task."""

    def __init__(self, database_url: str, read: Callable[..., Reading] | None = None,
                 today: Callable[[], date] = date.today):
        self.database_url, self.today = database_url, today
        self.read = read or (lambda *args: read_email(connect(), *args))

    async def execute(self, context: RequestContext, events: EventQueue):
        task = context.current_task
        if task is None:
            task = new_task_from_user_message(context.message)
            await events.enqueue_event(task)
        answer = TaskUpdater(events, task.id, task.context_id)

        async def say(finish, text: str):
            await finish(answer.new_agent_message([new_text_part(text)]))

        await answer.start_work()
        who = context.call_context.user.user_name
        try:
            # In a thread: the AI and the database would otherwise block all other callers.
            price = await asyncio.to_thread(self.price_for, task, context.message)
        except ValueError as problem:  # the question itself is not usable
            return await say(answer.reject, str(problem))
        except MessageRefused:
            log.warning("task %s from %s refused as an attack", task.id, who)
            return await say(answer.reject, "This message was refused by a safety check.")
        except (AIUnavailable, psycopg.OperationalError) as problem:
            log.error("task %s from %s failed: %s", task.id, who, problem)
            return await say(answer.failed, "The pricing agent can't work right now. Try again later.")

        log.info("task %s from %s: %s", task.id, who, price.next_step)
        if price.problems:
            return await say(answer.reject, "\n".join(price.problems))
        if price.questions:
            return await say(answer.requires_input, "\n".join(price.questions))
        await answer.add_artifact(
            [new_text_part(as_text(price)), new_data_part(as_data(price))], name="price")
        await answer.complete()

    async def cancel(self, context: RequestContext, events: EventQueue):
        await TaskUpdater(events, context.task_id, context.context_id).cancel()

    def price_for(self, task, message) -> Price:
        data = get_data_parts(message.parts)
        if data:
            reading = self._from_data(data)
        else:
            reading = self._from_text(task, message)
        with psycopg.connect(self.database_url) as conn:
            return calculate(reading, load_catalogue(conn), self.today())

    def _from_data(self, data: list) -> Reading:
        """No AI: the other agent already sent clear fields."""
        try:
            asked = PriceRequest.model_validate(data[0])
        except ValidationError as error:
            fields = ", ".join(".".join(map(str, e["loc"])) or "data" for e in error.errors())
            raise ValueError(f"Please check these fields: {fields}.") from None
        reading = Reading(Needs(
            is_quote_request=True, deliver_by=asked.deliver_by, delivery_town=asked.delivery_town,
            items=[Item(**item.model_dump(), quote=item.product) for item in asked.items]))
        if asked.deliver_by is None or asked.deliver_by <= self.today():
            reading.needs.deliver_by = None
            reading.missing.append("By which date do you need the delivery?")
        if not asked.delivery_town:
            reading.missing.append("To which town should we deliver?")
        return reading

    def _from_text(self, task, message) -> Reading:
        """The same Reader as for emails. It gets the whole conversation of this task."""
        asked = {m.message_id: get_message_text(m) for m in task.history if m.role == Role.ROLE_USER}
        asked[message.message_id] = get_message_text(message)
        text = "\n\n".join(asked.values()).strip()
        if not text:
            raise ValueError("The message is empty.")
        if len(text) > MAX_LETTERS:
            raise ValueError(f"The question is too long. The limit is {MAX_LETTERS} letters.")
        questions = []
        if len(asked) > 1:
            questions = [q for m in task.history if m.role == Role.ROLE_AGENT
                         for q in get_message_text(m).splitlines()]
            if task.status.HasField("message"):
                questions += get_message_text(task.status.message).splitlines()
        return self.read(text, self.today(), list(dict.fromkeys(questions)))


def as_text(price: Price) -> str:
    lines = [f"{line.quantity} x {line.product.name}: {line.total:,.2f} EUR" for line in price.lines]
    return "\n".join([*lines, f"Delivery: {price.delivery:,.2f} EUR",
                      f"Total without VAT: {price.net:,.2f} EUR", f"Total: {price.total:,.2f} EUR"])


def as_data(price: Price) -> dict:
    """Money as text ("4947.07"): some programs would round a JSON number."""
    return {
        "currency": "EUR",
        "lines": [{"sku": line.product.sku, "name": line.product.name, "quantity": line.quantity,
                   "unit_price": str(line.product.price),
                   "discount_percent": str(line.discount_percent),
                   "total": str(line.total)} for line in price.lines],
        "delivery": str(price.delivery), "net": str(price.net), "vat": str(price.vat),
        "total": str(price.total), "notes": price.notes,
    }


class PartnerKeys(AuthenticationBackend):
    """Everybody may read the agent card. Everything else needs a partner's key."""

    def __init__(self, database_url: str):
        self.database_url = database_url

    async def authenticate(self, request):
        if request.url.path == "/.well-known/agent-card.json":
            return None
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        name = None
        if scheme.lower() == "bearer" and key.strip():
            name = await asyncio.to_thread(self._find, key.strip())
        if name is None:
            raise AuthenticationError("Missing or invalid key.")
        return AuthCredentials(["partner"]), SimpleUser(name)

    def _find(self, key: str) -> str | None:
        with psycopg.connect(self.database_url) as conn:
            return find_partner(conn, key)


def create_app(database_url: str, url: str, agent: PricingAgent | None = None) -> Starlette:
    card = agent_card(url)
    handler = DefaultRequestHandler(
        agent_executor=agent or PricingAgent(database_url),
        # In memory: open tasks are gone after a restart. Each partner sees only its own tasks.
        task_store=InMemoryTaskStore(), agent_card=card)
    return Starlette(
        routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/a2a")],
        middleware=[Middleware(
            AuthenticationMiddleware, backend=PartnerKeys(database_url),
            on_error=lambda request, problem: JSONResponse(
                {"error": str(problem)}, status_code=401, headers={"WWW-Authenticate": "Bearer"}))])
