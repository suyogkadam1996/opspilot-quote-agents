"""The Orchestrator: the project manager of all workers.

It does no work itself. It
  1. writes down every email before anything else happens,
  2. starts the workers in the right order,
  3. saves the progress after every step,
  4. when a worker fails, keeps the finished work and can go on from that step later,
  5. stops before anything is sent, and waits until a person has decided.

THE ROUTE
  start -> read -> price -> write -> approval -> send -> end
             \\        \\       ^          |  \\
              \\        \\      +- change -+   +- reject -> end
               +--------+-> end   (a person takes over)

The route is a LangGraph graph: "nodes" are the steps, "edges" are the arrows between them.
A "checkpoint" is the saved progress after a step, like a saved game. While we wait for a person,
no program has to run: the checkpoint waits in the database, for minutes or for weeks.
"""

import logging
import operator
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Annotated, TypedDict

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from pydantic import TypeAdapter

from .ai import AIUnavailable, MessageRefused, connect
from .book import Book
from .catalogue import load_catalogue
from .pricer import Price, calculate
from .reader import Reading, read_email
from .writer import Draft, write_email

log = logging.getLogger("opspilot")

# The status of a request, in words our team understands.
WORKING = "working"
STOPPED = "stopped"
PERSON = "give to a person"
APPROVAL = "waiting for approval"
REJECTED = "rejected"
SENT = {"quote": "quote sent", "questions": "waiting for customer"}

# Translate our objects to plain data and back, because progress is stored in the database.
READING, PRICE, DRAFT = TypeAdapter(Reading), TypeAdapter(Price), TypeAdapter(Draft)


class State(TypedDict, total=False):
    """The folder that travels from worker to worker."""

    number: int
    email: str
    received_on: str
    reading: dict
    price: dict
    draft: dict
    draft_no: int
    comment: str | None                              # what the manager wants changed
    next_step: str
    reason: str | None                               # why a person must take over
    steps: Annotated[list[str], operator.add]        # each worker ADDS a line to this list


@dataclass(frozen=True)
class Workers:
    """Who does each step. Tests and fire drills put in other workers here."""

    read: Callable[[str, date], Reading]
    price: Callable[[Reading], Price]
    write: Callable[[str, Reading, Price, int, str | None], Draft]
    send: Callable[[Book, int, int, Draft], None] = (
        lambda book, number, draft_no, draft: book.send(number, draft_no, draft.subject, draft.body))


def real_workers(database_url: str) -> Workers:
    def read(email: str, received_on: date) -> Reading:
        return read_email(connect(), email, received_on)

    def price(reading: Reading) -> Price:
        with psycopg.connect(database_url) as conn:
            return calculate(reading, load_catalogue(conn), date.today())

    def write(email: str, reading: Reading, price: Price, number: int, comment: str | None) -> Draft:
        return write_email(connect(), email, reading, price, date.today(), number, comment)

    return Workers(read, price, write)


def build_route(workers: Workers, book: Book, saver):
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

    def write(state: State) -> State:
        draft = workers.write(
            state["email"], READING.validate_python(state["reading"]),
            PRICE.validate_python(state["price"]), state["number"], state.get("comment"))
        draft_no = state.get("draft_no", 0) + 1
        return {"draft": DRAFT.dump_python(draft, mode="json"), "draft_no": draft_no,
                "steps": [f"Writer: draft {draft_no} ({draft.kind})"]}

    def approval(state: State) -> State:
        # interrupt() saves everything and stops here. When a person has decided, this function
        # starts again from its first line, and interrupt() returns the decision.
        answer = interrupt("Please decide about this draft.")
        book.add_decision(state["number"], state["draft_no"], answer)
        done = {"approve": "approved", "change": "wants a change", "reject": "rejected"}
        return {
            "next_step": answer["decision"], "comment": answer.get("comment"),
            "reason": answer.get("comment") if answer["decision"] == "reject" else None,
            "steps": [f"{answer['by']}: {done[answer['decision']]}"
                      + (f" ({answer['comment']})" if answer.get("comment") else "")],
        }

    def send(state: State) -> State:
        draft = DRAFT.validate_python(state["draft"])
        workers.send(book, state["number"], state["draft_no"], draft)
        return {"next_step": SENT[draft.kind], "steps": ["Email sent (saved in the outbox)"]}

    def after_reading(state: State) -> str:
        # With missing details we still go to the Pricer: it may have questions too, and the
        # customer should get all of them in one email.
        return END if state["next_step"] == PERSON else "price"

    def after_pricing(state: State) -> str:
        return END if state["next_step"] == PERSON else "write"

    def after_approval(state: State) -> str:
        return {"approve": "send", "change": "write"}.get(state["next_step"], END)

    route = StateGraph(State)
    for name, step in [("read", read), ("price", price), ("write", write),
                       ("approval", approval), ("send", send)]:
        route.add_node(name, step)
    route.add_edge(START, "read")
    route.add_conditional_edges("read", after_reading, ["price", END])
    route.add_conditional_edges("price", after_pricing, ["write", END])
    route.add_edge("write", "approval")
    route.add_conditional_edges("approval", after_approval, ["send", "write", END])
    route.add_edge("send", END)  # the only arrow to "send" starts at "approval"
    return route.compile(checkpointer=saver)


class Orchestrator:
    def __init__(self, conn: psycopg.Connection, saver: PostgresSaver, workers: Workers):
        self.book = Book(conn)
        self.route = build_route(workers, self.book, saver)

    def receive(self, email: str, received_on: date) -> int:
        """Write the email down first. Returns the number of the request."""
        return self.book.add(email, received_on)

    def run(self, number: int) -> str:
        """Start a request, or go on where it stopped. Returns the new status."""
        request = self.book.find(number)
        saved = self.route.get_state(self._place(number))
        if not saved.values:
            return self._go(number, {"number": number, "email": request["email"],
                                     "received_on": request["received_on"].isoformat()})
        if saved.interrupts:  # only decide() may go on from here
            self.book.note(number, APPROVAL)
            return APPROVAL
        if saved.next:
            return self._go(number, None)  # None = continue with the saved folder
        if "price" in saved.values and "draft" not in saved.values and saved.values["next_step"] != PERSON:
            # Finished before the Writer existed: go on after the Pricer, on today's route.
            self.route.update_state(self._place(number), {"number": number}, as_node="price")
            return self._go(number, None)
        return request["status"]

    def decide(self, number: int, decision: str, by: str, comment: str | None = None) -> str:
        """A person has decided: "approve", "change" or "reject". Returns the new status."""
        if decision not in ("approve", "change", "reject") or not by.strip():
            raise ValueError("A decision needs a name and one of: approve, change, reject.")
        if decision == "change" and not (comment or "").strip():
            raise ValueError("Please say what should be changed.")
        self.book.find(number)
        if not self.book.claim(number, APPROVAL, WORKING):
            raise ValueError(f"Request {number} is not waiting for approval.")
        return self._go(number, Command(resume={"decision": decision, "by": by, "comment": comment}))

    def progress(self, number: int) -> tuple[State, str | None]:
        """The saved folder, and the step that comes next (None = finished)."""
        saved = self.route.get_state(self._place(number))
        return saved.values, (saved.next[0] if saved.next else None)

    def _go(self, number: int, folder) -> str:
        """Let LangGraph work until the end, a pause or a problem, and note the result."""
        self.book.note(number, WORKING)
        try:
            # "sync": the progress is saved before the next worker starts.
            self.route.invoke(folder, self._place(number), durability="sync")
        except Exception as problem:
            # Whatever went wrong, the request stays in the list and can be continued.
            if not isinstance(problem, (AIUnavailable, psycopg.Error)):
                log.exception("request %s: unexpected problem", number)
            self.book.note(number, STOPPED, str(problem) or type(problem).__name__)
            return STOPPED
        saved = self.route.get_state(self._place(number))
        if saved.interrupts:
            status = APPROVAL
        else:
            status = REJECTED if saved.values["next_step"] == "reject" else saved.values["next_step"]
        self.book.note(number, status, saved.values.get("reason"))
        return status

    @staticmethod
    def _place(number: int) -> dict:
        """Where LangGraph keeps the progress of this request."""
        return {"configurable": {"thread_id": f"request-{number}"}}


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
