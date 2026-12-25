"""The Orchestrator: the project manager of all workers.

It does no work itself. It
  1. writes down every email before anything else happens,
  2. starts the workers in the right order,
  3. saves the progress after every step,
  4. when a worker fails, keeps the finished work and can go on from that step later.

THE ROUTE
  start -> read -> price -> end
             \\-> end   (a complaint or an attack: a person takes over, no price needed)

The route is a LangGraph graph: "nodes" are the steps, "edges" are the arrows between them.
A "checkpoint" is the saved progress after a step, like a saved game.
"""

import logging
import operator
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from email import message_from_string
from email.policy import default as modern
from typing import Annotated, TypedDict

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg.rows import dict_row
from pydantic import TypeAdapter

from .ai import AIUnavailable, MessageRefused, connect
from .catalogue import load_catalogue
from .pricer import Price, calculate
from .reader import Reading, read_email

log = logging.getLogger("opspilot")

PERSON = "give to a person"
STOPPED = "stopped"

# Translate our objects to plain data and back, because progress is stored in the database.
READING, PRICE = TypeAdapter(Reading), TypeAdapter(Price)


class State(TypedDict, total=False):
    """The folder that travels from worker to worker."""

    email: str
    received_on: str
    reading: dict
    price: dict
    next_step: str
    reason: str                                      # why a person must take over
    steps: Annotated[list[str], operator.add]        # each worker ADDS a line to this list


@dataclass(frozen=True)
class Workers:
    """Who does each step. Tests and fire drills put in other workers here."""

    read: Callable[[str, date], Reading]
    price: Callable[[Reading], Price]


def real_workers(database_url: str) -> Workers:
    def read(email: str, received_on: date) -> Reading:
        return read_email(connect(), email, received_on)

    def price(reading: Reading) -> Price:
        with psycopg.connect(database_url) as conn:
            return calculate(reading, load_catalogue(conn), date.today())

    return Workers(read, price)


def build_route(workers: Workers, saver) -> object:
    """Draw the map: which steps exist, and which arrow leads where."""

    def read(state: State) -> State:
        try:
            reading = workers.read(state["email"], date.fromisoformat(state["received_on"]))
        except MessageRefused as problem:  # not a failure: this is the right answer to an attack
            return {"next_step": PERSON, "reason": str(problem), "steps": ["Reader: refused"]}
        if not reading.needs.is_quote_request:
            return {"next_step": PERSON, "reason": "This email is not a request for a price.",
                    "steps": ["Reader: not a price request"]}
        found = len(reading.needs.items)
        return {
            "reading": READING.dump_python(reading, mode="json"),
            "next_step": reading.next_step,
            "steps": [f"Reader: found {found} product{'' if found == 1 else 's'}"],
        }

    def price(state: State) -> State:
        result = workers.price(READING.validate_python(state["reading"]))
        return {
            "price": PRICE.dump_python(result, mode="json"),
            "next_step": result.next_step,
            "steps": [f"Pricer: priced {len(result.lines)}, open questions {len(result.questions)}"],
        }

    def after_reading(state: State) -> str:
        # With missing details we still go to the Pricer: it may have questions too, and the
        # customer should get all of them in one email.
        return END if state["next_step"] == PERSON else "price"

    route = StateGraph(State)
    route.add_node("read", read)
    route.add_node("price", price)
    route.add_edge(START, "read")
    route.add_conditional_edges("read", after_reading, ["price", END])
    route.add_edge("price", END)
    return route.compile(checkpointer=saver)


class Orchestrator:
    def __init__(self, conn: psycopg.Connection, saver: PostgresSaver, workers: Workers):
        self.conn = conn
        self.route = build_route(workers, saver)

    def receive(self, email: str, received_on: date) -> int:
        """Write the email down first. Returns the number of the request."""
        headers = message_from_string(email, policy=modern)
        row = self.conn.execute(
            "INSERT INTO requests (sender, subject, email, received_on)"
            " VALUES (%s, %s, %s, %s) RETURNING id",
            (str(headers["from"] or "unknown"), str(headers["subject"] or "no subject"),
             email, received_on)).fetchone()
        return row["id"]

    def run(self, request_id: int) -> str:
        """Start a request, or go on where it stopped. Returns the new status."""
        request = self.find(request_id)
        place = self._place(request_id)
        progress = self.route.get_state(place)
        if progress.values and not progress.next:
            return request["status"]  # nothing left to do
        # None means: no new folder, continue with the saved one.
        folder = None if progress.values else {
            "email": request["email"], "received_on": request["received_on"].isoformat()}
        self._note(request_id, "working")
        try:
            # "sync": the progress is saved before the next worker starts.
            state = self.route.invoke(folder, place, durability="sync")
        except Exception as problem:
            # Whatever went wrong, the request stays in the list and can be continued.
            if not isinstance(problem, (AIUnavailable, psycopg.Error)):
                log.exception("request %s: unexpected problem", request_id)
            self._note(request_id, STOPPED, str(problem) or type(problem).__name__)
            return STOPPED
        self._note(request_id, state["next_step"], state.get("reason"))
        return state["next_step"]

    def find(self, request_id: int) -> dict:
        row = self.conn.execute("SELECT * FROM requests WHERE id = %s", (request_id,)).fetchone()
        if row is None:
            raise LookupError(f"There is no request {request_id}.")
        return row

    def all(self) -> list[dict]:
        return self.conn.execute("SELECT * FROM requests ORDER BY id").fetchall()

    def progress(self, request_id: int) -> tuple[State, str | None]:
        """The saved folder, and the step that comes next (None = finished)."""
        saved = self.route.get_state(self._place(request_id))
        return saved.values, (saved.next[0] if saved.next else None)

    def _note(self, request_id: int, status: str, problem: str | None = None):
        self.conn.execute(
            "UPDATE requests SET status = %s, problem = %s, updated_at = now() WHERE id = %s",
            (status, problem, request_id))

    @staticmethod
    def _place(request_id: int) -> dict:
        """Where LangGraph keeps the progress of this request."""
        return {"configurable": {"thread_id": f"request-{request_id}"}}


@contextmanager
def open_orchestrator(database_url: str, workers: Workers | None = None) -> Iterator[Orchestrator]:
    with (
        PostgresSaver.from_conn_string(database_url) as saver,
        # autocommit: every note is saved at once, also if the program stops a moment later.
        psycopg.connect(database_url, autocommit=True, row_factory=dict_row) as conn,
    ):
        yield Orchestrator(conn, saver, workers or real_workers(database_url))


def create_progress_tables(database_url: str):
    with PostgresSaver.from_conn_string(database_url) as saver:
        saver.setup()
