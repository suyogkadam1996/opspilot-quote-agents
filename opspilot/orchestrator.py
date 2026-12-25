"""The Orchestrator: the project manager of all workers.

It does no work itself. It
  1. writes down every email before anything else happens,
  2. starts the workers in the right order,
  3. saves the progress after every step,
  4. when a worker fails, keeps the finished work and tries that step again later,
  5. stops before anything is sent, and waits until a person has decided.

THE ROUTE, from the email to the quote
  start -> read -> price -> write -> approval -> send -> end
            ^ \\       \\       ^          |  \\       \\
            |  \\       \\      +- change -+   \\       \\
            |   +-------+-> end               +-> end  +-> answer (only after questions)
            |     (a person takes over)     (rejected)       |
            +------------------------------------------------+

  and from the quote to the order
  send -> reply -> read_reply -> confirm -> approval -> send -> end
                       \\-> end   (the customer says no, or a person must answer)

The route is a LangGraph graph: "nodes" are the steps, "edges" are the arrows between them.
A "checkpoint" is the saved progress after a step, like a saved game. While we wait for a person,
no program has to run: the checkpoint waits in the database, for minutes or for weeks.
"""

import logging
import operator
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, TypedDict

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from pydantic import TypeAdapter

from .ai import AIUnavailable, MessageRefused, connect
from .book import WAITS, Book, Busy
from .catalogue import load_catalogue
from .pricer import Price, calculate
from .reader import Reading, read_email
from .replies import Reply, read_reply
from .writer import VALID_DAYS, Draft, write_confirmation, write_email

log = logging.getLogger("opspilot")

# The status of a request, in words our team understands.
STOPPED = "stopped"
PERSON = "give to a person"
APPROVAL = "waiting for approval"
REJECTED = "rejected"
CUSTOMER = "waiting for customer"
# Problems that often go away by themselves. Anything else would fail again in the same way.
TEMPORARY = (AIUnavailable, psycopg.OperationalError, ConnectionError, TimeoutError)
QUOTED = "quote sent"
DECLINED = "customer said no"
SENT = {"quote": QUOTED, "questions": CUSTOMER, "order": "order created"}
PAUSES = {"approval": APPROVAL, "answer": CUSTOMER, "reply": QUOTED}  # the steps that wait for somebody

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
    questions: list[str]                             # what we asked the customer
    answers_read: int
    reply: str                                       # what the customer wrote about our quote
    replied_on: str
    next_step: str
    reason: str | None                               # why a person must take over
    steps: Annotated[list[str], operator.add]        # each worker ADDS a line to this list


@dataclass(frozen=True)
class Workers:
    """Who does each step. Tests and fire drills put in other workers here."""

    read: Callable[[str, date, list[str]], Reading]
    price: Callable[[Reading], Price]
    write: Callable[[str, Reading, Price, int, str | None], Draft]
    read_reply: Callable[[str, Price], Reply]
    send: Callable[[Book, int, int, Draft], None] = (
        lambda book, number, draft_no, draft: book.send(number, draft_no, draft.subject, draft.body))


def real_workers(database_url: str) -> Workers:
    def read(email: str, received_on: date, questions: list[str]) -> Reading:
        return read_email(connect(), email, received_on, questions)

    def price(reading: Reading) -> Price:
        with psycopg.connect(database_url) as conn:
            return calculate(reading, load_catalogue(conn), date.today())

    def write(email: str, reading: Reading, price: Price, number: int, comment: str | None) -> Draft:
        return write_email(connect(), email, reading, price, date.today(), number, comment)

    def read_the_reply(email: str, price: Price) -> Reply:
        return read_reply(connect(), email, [price.total, price.net])

    return Workers(read, price, write, read_the_reply)


def build_route(workers: Workers, book: Book, saver):
    """Draw the map: which steps exist, and which arrow leads where."""

    def read(state: State) -> State:
        try:
            reading = workers.read(state["email"], date.fromisoformat(state["received_on"]),
                                   state.get("questions", []))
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
        steps = ["Email sent (saved in the outbox)"]
        # A transaction: the confirmation and the order are both saved, or neither.
        with book.conn.transaction():
            workers.send(book, state["number"], state["draft_no"], draft)
            if draft.kind == "order":
                book.add_order(state["number"], state["draft_no"],
                               READING.validate_python(state["reading"]).needs,
                               PRICE.validate_python(state["price"]))
                steps.append("Order created")
        return {"next_step": SENT[draft.kind], "steps": steps}

    def answer(state: State) -> State:
        # The second pause: now we wait for the customer. The answer is added to the first email,
        # and the Reader starts again with both.
        reply = interrupt("Waiting for the customer's answer.")
        return {
            "email": f"{state['email'].strip()}\n\n--- The customer's answer ---\n{reply['email']}",
            "received_on": reply["received_on"], "questions": state["price"]["questions"],
            "answers_read": state.get("answers_read", 0) + 1, "comment": None,
            "steps": ["Customer: answered"],
        }

    def reply(state: State) -> State:
        # The third pause: the customer thinks about our quote.
        answer = interrupt("Waiting for the customer's decision.")
        return {"reply": answer["email"], "replied_on": answer["received_on"],
                "answers_read": state.get("answers_read", 0) + 1, "comment": None,
                "steps": ["Customer: replied to the quote"]}

    def read_the_reply(state: State) -> State:
        try:
            result = workers.read_reply(state["reply"], PRICE.validate_python(state["price"]))
        except MessageRefused as problem:
            return {"next_step": PERSON, "reason": str(problem), "steps": ["Reply Reader: refused"]}
        steps = [f"Reply Reader: {result.decision} ('{' '.join(result.quote.split())}')"]
        if result.decision == "decline":
            return {"next_step": DECLINED, "steps": steps}
        if result.decision == "other":
            return {"next_step": PERSON, "reason": "The customer did not simply say yes or no.",
                    "steps": steps}
        valid_until = DRAFT.validate_python(state["draft"]).valid_until
        if valid_until is None:  # a quote from before we stored this date
            valid_until = book.sent(state["number"])[-1]["sent_at"].date() + timedelta(days=VALID_DAYS)
        if date.fromisoformat(state["replied_on"]) > valid_until:
            return {"next_step": PERSON, "steps": steps,
                    "reason": f"The customer said yes, but the quote was valid until {valid_until}."}
        return {"next_step": "confirm", "steps": steps}

    def confirm(state: State) -> State:
        draft = write_confirmation(READING.validate_python(state["reading"]),
                                   PRICE.validate_python(state["price"]), state["number"],
                                   state["reply"].partition("\n\n")[2] or state["reply"])
        draft_no = state["draft_no"] + 1
        return {"draft": DRAFT.dump_python(draft, mode="json"), "draft_no": draft_no,
                "steps": [f"Order confirmation: draft {draft_no}"]}

    def after_sending(state: State) -> str:
        return {CUSTOMER: "answer", QUOTED: "reply"}.get(state["next_step"], END)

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
                       ("approval", approval), ("send", send), ("answer", answer),
                       ("reply", reply), ("read_reply", read_the_reply), ("confirm", confirm)]:
        route.add_node(name, step)
    route.add_edge(START, "read")
    route.add_conditional_edges("read", after_reading, ["price", END])
    route.add_conditional_edges("price", after_pricing, ["write", END])
    route.add_edge("write", "approval")
    route.add_conditional_edges("approval", after_approval, ["send", "write", END])
    # The only arrow to "send" starts at "approval".
    route.add_conditional_edges("send", after_sending, ["answer", "reply", END])
    route.add_edge("answer", "read")
    route.add_edge("reply", "read_reply")
    route.add_conditional_edges(
        "read_reply", lambda state: "confirm" if state["next_step"] == "confirm" else END,
        ["confirm", END])
    route.add_edge("confirm", "approval")
    return route.compile(checkpointer=saver)


class Orchestrator:
    def __init__(self, conn: psycopg.Connection, saver: PostgresSaver, workers: Workers):
        self.book = Book(conn)
        self.route = build_route(workers, self.book, saver)

    def receive(self, email: str, received_on: date, message_id: str | None = None,
                visitor: str | None = None) -> tuple[int, bool]:
        """Write the email down first. Returns its number, and False if it is already here."""
        return self.book.add(email, received_on, message_id, visitor)

    def work(self) -> Iterator[tuple[int, str]]:
        """Do everything that is due now. A program calls this again and again."""
        for request in self.book.due():
            number = request["id"]
            try:
                if request["attempts"] > len(WAITS):  # crashed again and again, without an error
                    with self.book.reserved(number):
                        yield number, self.book.fail(number, "The program stopped while working.", True)
                else:
                    yield number, self.run(number)
            except Busy:
                continue  # another program has it

    def run(self, number: int) -> str:
        """Start a request, or go on where it stopped. Returns the new status."""
        with self.book.reserved(number):
            return self._run(number)

    def _run(self, number: int) -> str:
        request = self.book.find(number)
        saved = self.route.get_state(self._place(number))
        if not saved.values:
            return self._go(number, {"number": number, "email": request["email"],
                                     "received_on": request["received_on"].isoformat()})
        if saved.interrupts:
            if saved.next[0] in ("answer", "reply"):
                new = self.book.answers(number)[saved.values.get("answers_read", 0):]
                if new:
                    return self._go(number, Command(resume={
                        "email": new[0]["email"], "received_on": new[0]["received_on"].isoformat()}))
            # Still waiting. Only decide() or a customer's answer lets it go on.
            self.book.note(number, PAUSES[saved.next[0]])
            return PAUSES[saved.next[0]]
        if saved.next:
            return self._go(number, None)  # None = continue with the saved folder
        if "price" in saved.values and "draft" not in saved.values and saved.values["next_step"] != PERSON:
            # Finished before the Writer existed: go on after the Pricer, on today's route.
            self.route.update_state(self._place(number), {"number": number}, as_node="price")
            return self._go(number, None)
        if saved.values["next_step"] in (CUSTOMER, QUOTED):
            # Its email was sent before the route could wait for the customer.
            self.route.update_state(self._place(number), {}, as_node="send")
            return self._go(number, None)
        return request["status"]

    def answer(self, number: int, email: str, received_on: date) -> str:
        """The customer has answered our questions or our quote. Returns the new status."""
        before = self.book.find(number)["status"]
        if before not in (CUSTOMER, QUOTED):
            raise ValueError(f"Request {number} is not waiting for an answer.")
        self.book.add_answer(number, email, received_on)  # written down first, as always
        status = self.run(number)
        # A request on the older route first had to reach the waiting step.
        return self.run(number) if status == before else status

    def decide(self, number: int, decision: str, by: str, comment: str | None = None) -> str:
        """A person has decided: "approve", "change" or "reject". Returns the new status."""
        if decision not in ("approve", "change", "reject") or not by.strip():
            raise ValueError("A decision needs a name and one of: approve, change, reject.")
        if decision == "change" and not (comment or "").strip():
            raise ValueError("Please say what should be changed.")
        with self.book.reserved(number):
            if self.book.find(number)["status"] != APPROVAL:
                raise ValueError(f"Request {number} is not waiting for approval.")
            if decision == "change" and self.progress(number)[0]["draft"]["kind"] == "order":
                raise ValueError("An order confirmation can't be changed, only approved or rejected.")
            return self._go(number, Command(
                resume={"decision": decision, "by": by, "comment": comment}))

    def forget(self, number: int):
        """Delete a request with its saved progress."""
        with self.book.reserved(number):
            self.route.checkpointer.delete_thread(f"request-{number}")
            self.book.delete(number)

    def progress(self, number: int) -> tuple[State, str | None]:
        """The saved folder, and the step that comes next (None = finished)."""
        saved = self.route.get_state(self._place(number))
        return saved.values, (saved.next[0] if saved.next else None)

    def _go(self, number: int, folder) -> str:
        """Let LangGraph work until the end, a pause or a problem, and note the result."""
        self.book.begin(number)
        try:
            # "sync": the progress is saved before the next worker starts.
            self.route.invoke(folder, self._place(number), durability="sync")
        except Exception as problem:
            # Whatever went wrong, the request stays in the list and can be continued.
            temporary = isinstance(problem, TEMPORARY)
            if not temporary:
                log.exception("request %s: unexpected problem", number)
            return self.book.fail(number, str(problem) or type(problem).__name__, temporary)
        saved = self.route.get_state(self._place(number))
        if saved.interrupts:
            status = PAUSES[saved.next[0]]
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
