"""The web app: Tom's inbox, Nina's desk and Petra's budget check.

    streamlit run ui/app.py
"""

import os
import sys
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import streamlit as st
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# On Streamlit Cloud, keys come from its settings page. Copy them to where the code looks.
try:
    for _name, _value in st.secrets.items():
        if isinstance(_value, str):
            os.environ.setdefault(_name, _value)
except Exception:  # no secrets file: a codespace already has them
    pass
load_dotenv()

from a2a.helpers import get_data_parts, get_message_text  # noqa: E402
from a2a.types import TaskState  # noqa: E402

from finance.budget_agent import as_table, judge  # noqa: E402
from opspilot.ai import AIUnavailable  # noqa: E402
from opspilot.book import Busy  # noqa: E402
from opspilot.catalogue import open_database  # noqa: E402
from opspilot.demo import (  # noqa: E402
    ACCOUNTS,
    PASSWORD,
    arrive,
    example,
    forget_old_visits,
    prepare,
)
from opspilot.gateway import Gateway, direct_address  # noqa: E402
from opspilot.orchestrator import (  # noqa: E402
    APPROVAL,
    CUSTOMER,
    DECLINED,
    PERSON,
    QUOTED,
    REJECTED,
    STOPPED,
    open_orchestrator,
    real_workers,
)
from opspilot.setup import prepare_database  # noqa: E402
from opspilot.users import sign_in  # noqa: E402
from ui.finance_line import FinanceLine  # noqa: E402

MAX_ACTIONS = 20     # per visit: the demo shares one small free AI allowance
MAX_LETTERS = 1500

WHAT_THEY_DO = {
    "sales": ("Sales", "Sees every email and what the system makes of it"),
    "manager": ("Sales manager", "Approves, changes or rejects each email before it is sent"),
    "finance": ("Finance", "Asks our pricing agent if a purchase fits the budget (A2A)"),
}
EXAMPLES = [
    ("🏨 A hotel", "hotel", "40 chairs and 10 tables: everything is clear"),
    ("☕ A café", "cafe", "“Some bar stools”: details are missing"),
    ("😠 A complaint", "complaint", "Not a price request"),
    ("🛡️ An attack", "attack", "A hidden order: “1 euro per desk”"),
]
COLORS = {APPROVAL: "orange", CUSTOMER: "blue", QUOTED: "blue", STOPPED: "red", PERSON: "violet",
          REJECTED: "gray", DECLINED: "gray", "order created": "green"}
QUOTE_REPLIES = [
    ("👍 Yes", "Thank you, that sounds good. We accept your quote, please go ahead with the order."),
    ("🤔 Yes, but…", "Yes, that looks good! But could you do 15% off?"),
    ("👎 No", "Thank you, but we have decided to go with another supplier."),
]
DATABASE = direct_address(os.environ.get("DATABASE_URL", ""))
if DATABASE:
    os.environ["DATABASE_URL"] = DATABASE


@st.cache_resource(show_spinner="Waking up. This takes about a minute after a long sleep...")
def start_up() -> Gateway | None:
    """Runs once, when the app starts. In a codespace, Sentinel already runs in its own terminal."""
    prepare_database(DATABASE, demo=True)
    forget_old_visits(DATABASE)
    return None if os.environ.get("SENTINEL_URL") else Gateway(DATABASE)


# ---------------------------------------------------------------------------
# Sign-in
# ---------------------------------------------------------------------------
def let_in(email: str, password: str) -> bool:
    with open_database() as conn:
        user = sign_in(conn, email, password)
    if user is None:
        return False
    if "visitor" not in st.session_state:  # stays the same when they come back as somebody else
        st.session_state.visitor = uuid4().hex
        with st.spinner("Preparing your office..."):
            prepare(DATABASE, st.session_state.visitor)
    st.session_state.user = user
    return True


def sign_in_page():
    st.title("OpsPilot")
    st.caption("From a customer's email to an approved quote and an order, for a furniture shop.")
    with st.form("sign-in"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            if let_in(email, password):
                st.rerun()
            st.error("Wrong email or password.")
    with st.container(border=True):
        st.markdown(f"**Demo accounts** · sample data · password `{PASSWORD}`")
        for user in ACCOUNTS:
            left, right = st.columns([3, 1], vertical_alignment="center")
            role, what = WHAT_THEY_DO[user.role]
            left.markdown(f"**{role}** · `{user.email}`  \n{what}")
            if right.button(f"Sign in as {user.name}", key=user.email, width="stretch"):
                if let_in(user.email, PASSWORD):
                    st.rerun()
                st.error("This demo account isn't set up yet.")
        st.caption("Tip: as Tom, let the hotel's email arrive. Then sign out, and approve the quote as Nina.")


# ---------------------------------------------------------------------------
# Shared pieces
# ---------------------------------------------------------------------------
def allowed() -> bool:
    """Counts what costs AI calls."""
    st.session_state.actions = st.session_state.get("actions", 0) + 1
    if st.session_state.actions > MAX_ACTIONS:
        st.info(f"This demo allows {MAX_ACTIONS} AI actions per visit. Reload the page to start again.")
        return False
    return True


def status_badge(status: str) -> str:
    return f":{COLORS.get(status, 'gray')}-badge[{status}]"


def show_email(to: str, subject: str, body: str):
    # st.code shows text as text: no formatting, links or pictures from a stranger's email.
    st.code(f"To:      {to}\nSubject: {subject}\n\n{body}", language=None, wrap_lines=True)


def show_steps(steps: list[str]):
    lines = []
    for number, step in enumerate(steps, 1):
        who, _, what = step.partition(": ")
        lines.append(f"{number:>2}. {who:<20}{what}" if what else f"{number:>2}. {step}")
    st.code("\n".join(lines), language=None, wrap_lines=True)


def show_order(office, number: int):
    order = office.book.order(number)
    if order:
        with st.container(border=True):
            st.markdown(f"📦 **Order {number}** · {order['town']} · by {order['deliver_by']:%d %B %Y}")
            for line in office.book.order_lines(number):
                st.markdown(f"- {line['quantity']} × {line['name']} (`{line['sku']}`): {line['total']:,.2f} EUR")
            st.markdown(f"**Total with delivery and VAT: {order['total']:,.2f} EUR**")


def answer_email(sender: str, text: str) -> str:
    return f"From: {sender}\nSubject: Re: your email\n\nHello,\n\n{text}\n"


# ---------------------------------------------------------------------------
# Tom: the inbox
# ---------------------------------------------------------------------------
def sales_page(office):
    st.title("Inbox")
    st.caption("Every email is read, priced and answered with a draft. Nothing is sent before Nina approves it.")

    new = None
    with st.container(border=True):
        st.markdown("**Let an email arrive** (you play the customer)")
        columns = st.columns(len(EXAMPLES))
        for column, (label, name, hint) in zip(columns, EXAMPLES):
            if column.button(label, width="stretch"):
                new = example(name)
            column.caption(hint)
        with st.expander("Or write your own email"):
            with st.form("own", clear_on_submit=True):
                text = st.text_area("Please use no real private details", max_chars=MAX_LETTERS, height=120,
                                    placeholder="We need 12 black office chairs in Hamburg by 1 March. What would that cost?")
                if st.form_submit_button("Send") and text.strip():
                    new = f"From: You <visitor@customer.example>\nSubject: Your own email\n\n{text.strip()}\n"
        broken = st.toggle("Fire drill: break the Pricer",
                           help="The Pricer fails in the middle of the job. See that nothing gets lost.")

    if new and allowed():
        number = arrive(office, new, st.session_state.visitor)
        workers = real_workers(DATABASE)
        if broken:
            workers = replace(workers, price=out_of_order)
        with st.spinner("The workers are busy: Reader, Pricer, Writer..."), \
                open_orchestrator(DATABASE, workers) as team:
            team.run(number)
        st.session_state.open = number
        st.rerun()

    requests = office.book.of_visitor(st.session_state.visitor)
    st.subheader("Requests")
    # Open the one they worked on, or else the newest one where the visitor can do something.
    to_do = [r["id"] for r in requests if r["status"] in (CUSTOMER, QUOTED, STOPPED)]
    opened = st.session_state.get("open") or (to_do[0] if to_do else None)
    for request in requests:
        number = request["id"]
        title = f"**{number}** · {plain(request['subject'])} {status_badge(request['status'])}"
        with st.expander(title, expanded=number == opened):
            request_details(office, request)


def out_of_order(*_):
    raise AIUnavailable("Fire drill: the Pricer is broken.")


def request_details(office, request: dict):
    number, status = request["id"], request["status"]
    folder, _ = office.progress(number)
    st.markdown("**What the customer wrote**")
    st.code(request["email"], language=None, wrap_lines=True)
    st.markdown("**What the system did**")
    show_steps(folder.get("steps", []) or ["Nothing yet"])

    if status == STOPPED:
        st.error(f"{request['problem']} The finished steps are saved.")
        if st.button("Repair and continue", key=f"go{number}", type="primary") and allowed():
            with st.spinner("Going on from the step that failed..."):
                run_safely(lambda: office.run(number))
    elif status == APPROVAL:
        st.markdown("**The draft**")
        show_email(request["sender"], folder["draft"]["subject"], folder["draft"]["body"])
        st.info("Not sent yet: it waits for Nina. Sign out and sign in as Nina to decide.")
    elif status == PERSON:
        st.warning(f"{request['problem']} A person from the sales team answers this one.")
    show_order(office, number)

    for mail in office.book.sent(number):
        with st.expander(f"Sent: {plain(mail['subject'])}"):
            show_email(mail["recipient"], mail["subject"], mail["body"])
    if status in (CUSTOMER, QUOTED):
        play_customer(office, request, folder)


def play_customer(office, request: dict, folder: dict):
    number, reply = request["id"], None
    with st.container(border=True):
        if request["status"] == CUSTOMER:
            st.markdown("**You play the customer:** answer our questions")
            for question in folder["price"]["questions"]:
                st.markdown(f"- {plain(question)}")
            if request["email"] == example("cafe") and st.button("💬 Send a complete answer", key=f"c{number}"):
                reply = example("cafe_answer")
        else:
            st.markdown("**You play the customer:** what do you say to our quote?")
            for column, (label, text) in zip(st.columns(len(QUOTE_REPLIES)), QUOTE_REPLIES):
                if column.button(label, key=f"{label}{number}", width="stretch"):
                    reply = answer_email(request["sender"], text)
                column.caption(f"“{text}”")
        with st.form(f"reply{number}", clear_on_submit=True):
            text = st.text_input("Or in your own words", max_chars=400)
            if st.form_submit_button("Send") and text.strip():
                reply = answer_email(request["sender"], text.strip())
    if reply and allowed():
        with st.spinner("Reading the answer..."):
            run_safely(lambda: office.answer(number, reply, date.today()))


def run_safely(job):
    """Do something with a request. If somebody was faster, say so instead of crashing."""
    try:
        job()
    except (Busy, ValueError) as problem:
        st.session_state.message = str(problem)
    st.rerun()


def plain(text: str) -> str:
    """Show a visitor's text as text, not as formatting, links or pictures."""
    return "".join("\\" + c if c in "\\`*_{}[]()#+-.!|<>~$:" else c for c in text)


# ---------------------------------------------------------------------------
# Nina: the desk
# ---------------------------------------------------------------------------
def manager_page(office):
    st.title("Waiting for your decision")
    requests = office.book.of_visitor(st.session_state.visitor)
    waiting = [r for r in requests if r["status"] == APPROVAL]
    st.caption("No email leaves the house without you. The database refuses anything you did not approve.")
    if not waiting:
        st.success("Nothing is waiting for you. Sign in as Tom to let a new email arrive.")
    for request in waiting:
        decide(office, request)

    others = [r for r in requests if r["status"] != APPROVAL]
    if others:
        st.subheader("Everything else")
        for request in others:
            title = f"**{request['id']}** · {plain(request['subject'])} {status_badge(request['status'])}"
            with st.expander(title):
                folder, _ = office.progress(request["id"])
                show_steps(folder.get("steps", []) or ["Nothing yet"])
                show_order(office, request["id"])
                for d in office.book.decisions(request["id"]):
                    st.caption(f"Draft {d['draft_no']}: {d['decision']} by {plain(d['decided_by'])}, "
                               f"{d['decided_at']:%d %B %Y, %H:%M} UTC")


def decide(office, request: dict):
    number = request["id"]
    folder, _ = office.progress(number)
    draft, me = folder["draft"], st.session_state.user.name
    kind = {"quote": "Quote", "questions": "Questions to the customer", "order": "Order confirmation"}
    with st.container(border=True):
        st.markdown(f"#### {kind[draft['kind']]} · request {number}")
        with st.expander("What the customer wrote"):
            st.code(folder.get("reply") if draft["kind"] == "order" else folder["email"],
                    language=None, wrap_lines=True)
        show_email(request["sender"], draft["subject"], draft["body"])
        for note in draft["notes"]:
            st.markdown(f"💡 {plain(note)}")

        if st.button("✅ Approve and send", key=f"yes{number}", type="primary"):
            with st.spinner("Sending..."):
                run_safely(lambda: office.decide(number, "approve", me))
        with st.form(f"no{number}"):
            comment = st.text_input("Your comment", max_chars=300,
                                    placeholder="For example: Wish them good luck with the renovation")
            left, right = st.columns(2)
            change = draft["kind"] != "order" and left.form_submit_button("✏️ Ask for a change", width="stretch")
            reject = right.form_submit_button("❌ Reject", width="stretch")
        if change:
            if not comment.strip():
                st.warning("Please write what should be changed.")
            elif allowed():
                with st.spinner("The Writer writes a new draft..."):
                    run_safely(lambda: office.decide(number, "change", me, comment.strip()))
        if reject:
            run_safely(lambda: office.decide(number, "reject", me, comment.strip() or None))


# ---------------------------------------------------------------------------
# Petra: the budget check
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner="Calling the pricing agent...")
def finance_line() -> FinanceLine:
    return FinanceLine(DATABASE)


def finance_page():
    st.title("Does it fit the budget?")
    st.caption("You are in another team, without access to the price list. Your agent asks the sales "
               "team's pricing agent, over the A2A protocol.")
    line = finance_line()
    talk = st.session_state.setdefault("talk", {"lines": [], "task": None, "budget": 5000})

    waiting = talk["task"] is not None and talk["task"].status.state == TaskState.TASK_STATE_INPUT_REQUIRED
    with st.form("budget", clear_on_submit=waiting):
        if waiting:
            text = st.text_input("Your answer", placeholder="Hamburg")
            budget = talk["budget"]
        else:
            text = st.text_input("What do you want to buy?", max_chars=400,
                                 value="What would 12 office chairs and 12 office desks cost, by 1 March?")
            budget = st.number_input("Budget in euros, with VAT", min_value=1, max_value=10_000_000, value=5000)
        go = st.form_submit_button("Send the answer" if waiting else "Ask the pricing agent", type="primary")
    if go and text.strip() and allowed():
        if not waiting:
            talk = st.session_state.talk = {"lines": [], "task": None, "budget": budget}
        with st.spinner("The two agents are talking..."):
            talk["task"] = line.ask(text.strip(), talk["task"])
        talk["lines"].append(("Finance's agent", text.strip()))
        talk["lines"].append(("Pricing agent", answer_of(talk["task"])))
        st.rerun()

    for who, text in talk["lines"]:
        with st.chat_message(who, avatar="🧾" if who.startswith("Finance") else "🪑"):
            st.markdown(f"**{who}**")
            st.code(text, language=None, wrap_lines=False)
    task = talk["task"]
    if task is not None and task.status.state == TaskState.TASK_STATE_COMPLETED:
        verdict = judge(get_data_parts(task.artifacts[0].parts)[0], Decimal(talk["budget"]))
        (st.success if verdict.startswith("YES") else st.error)(verdict)

    with st.expander("How does Petra's agent know whom to ask?"):
        st.markdown("It reads the pricing agent's **agent card**, a public page that says what it can do. "
                    "Then it shows its key and asks. It uses none of the sales team's code or data.")
        skill = line.card.skills[0]
        st.code(f"Name:   {line.card.name}\nFrom:   {line.card.provider.organization}\n"
                f"Skill:  {skill.name}\n        {skill.description}", language=None, wrap_lines=True)


def answer_of(task) -> str:
    if task.status.state == TaskState.TASK_STATE_COMPLETED:
        return as_table(get_data_parts(task.artifacts[0].parts)[0])
    return get_message_text(task.status.message)


# ---------------------------------------------------------------------------
def sign_out():
    # The visitor's number stays, so Tom's emails are still there when they come back as Nina.
    for key in ("user", "talk", "open"):
        st.session_state.pop(key, None)


def main():
    st.set_page_config(page_title="OpsPilot", page_icon="🪑", layout="centered")
    if not DATABASE:
        st.error("DATABASE_URL is not set.")
        return
    try:
        gateway = start_up()
    except (psycopg.OperationalError, psycopg.ProgrammingError):
        # Without the technical text: it could contain the address.
        st.error("Can't reach the database. Please check DATABASE_URL in the app's secrets.")
        return
    except RuntimeError as problem:  # Sentinel could not start; its messages contain no secrets
        st.error(f"{problem} Please reload the page in a minute.")
        return
    if gateway:
        gateway.ensure()
    user = st.session_state.get("user")
    if user is None:
        sign_in_page()
        return
    with st.sidebar:
        st.markdown(f"**{user.name}** · {WHAT_THEY_DO[user.role][0]}")
        st.button("Sign out", on_click=sign_out, width="stretch")
        st.caption("OakRoom Furniture is a made-up shop. No real emails are sent. "
                   "You see only the requests of your own visit.")
    if message := st.session_state.pop("message", None):
        st.warning(message)
    if user.role == "finance":
        finance_page()
        return
    with open_orchestrator(DATABASE) as office:
        (sales_page if user.role == "sales" else manager_page)(office)


main()
