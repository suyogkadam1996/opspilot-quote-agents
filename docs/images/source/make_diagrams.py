"""Draws the README diagrams as SVG (diagrams as code).

Run:  python docs/images/source/make_diagrams.py
Then open each .svg in a browser and save a screenshot as docs/images/<name>.png (1.5x scale, without the
empty strip at the top). Edit the boxes and arrows below to change a diagram.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from svgkit import *  # noqa: E402,F403

BROWN = "#7a6a3a"

# ======================= 1. PROCESS FLOW (swimlanes) =======================
s = SVG(2200, 750)
s.lane(20, 70, 2160, 160, "Customer", "#fbfdfc", GREEN)
s.lane(20, 230, 2160, 270, "OpsPilot", BLUE_BG, BLUE)
s.lane(20, 500, 2160, 230, "Sales team", "#fbfdfc", BROWN)

# customer lane
s.pill(180, 150, 190, 46, "Sends an email")
s.box(1400, 150, 190, 60, ["Answers our questions", "“8 stools, to Ulm”"])
s.box(1625, 150, 180, 60, ["Reads the quote", "and replies"])
s.pill(2060, 150, 190, 46, "Order confirmed")

# OpsPilot lane
s.box(180, 350, 170, 64, ["Stores the email", "before anything else"], stroke=BLUE)
s.box(385, 350, 170, 64, ["Reader (AI)", "what, how many, when?"], stroke=BLUE)
s.diamond(585, 350, 150, 110, ["A price", "request?"])
s.box(775, 350, 160, 64, ["Pricer (code)", "price, stock, delivery"], stroke=BLUE)
s.box(990, 350, 190, 74, ["Writer (AI + code)", "a quote, or questions", "if details are missing"], stroke=BLUE)
s.box(1200, 350, 150, 64, ["Sends it", "once, never twice"], stroke=BLUE)
s.diamond(1400, 350, 150, 110, ["Quote or", "questions?"])
s.box(1625, 350, 180, 64, ["Reply Reader (AI)", "code checks the price"], stroke=BLUE)
s.diamond(1820, 350, 140, 110, ["A clear", "yes?"])
s.box(2020, 350, 180, 64, ["Order confirmation", "written by code"], stroke=BLUE)

# sales lane
s.pill(585, 610, 200, 46, "A person answers")
s.box(990, 610, 190, 64, ["Manager reads the draft", "takes minutes or days"])
s.diamond(1200, 610, 150, 110, ["Approve?"])
s.pill(1420, 610, 170, 46, "Request closed")
s.pill(1820, 610, 190, 46, "A person answers")
s.box(2020, 610, 170, 64, ["Manager approves", "the order"])

s.arrow([(180, 173), (180, 316)])
s.arrow([(265, 350), (298, 350)])
s.arrow([(470, 350), (508, 350)])
s.arrow([(660, 350), (693, 350)], label="yes", label_at=(676, 332))
s.arrow([(585, 405), (585, 585)], label="no, or an attack", label_at=(585, 470))
s.arrow([(855, 350), (893, 350)])
s.arrow([(990, 387), (990, 576)])
s.arrow([(1085, 610), (1123, 610)])
s.arrow([(1200, 555), (1200, 384)], label="yes", label_at=(1200, 470))
s.arrow([(1275, 610), (1333, 610)], label="reject", label_at=(1304, 592))
s.arrow([(1200, 665), (1200, 705), (870, 705), (870, 440), (925, 440), (925, 389)], label="change it", label_at=(1030, 705))
s.arrow([(1275, 350), (1323, 350)])
s.arrow([(1400, 295), (1400, 182)], label="questions", label_at=(1400, 248))
s.arrow([(1305, 150), (385, 150), (385, 316)], label="the Reader starts again with both emails", label_at=(845, 150))
s.arrow([(1475, 350), (1510, 350), (1510, 150), (1533, 150)], label="quote", label_at=(1510, 270))
s.arrow([(1625, 180), (1625, 316)])
s.arrow([(1715, 350), (1748, 350)])
s.arrow([(1890, 350), (1928, 350)], label="yes", label_at=(1909, 332))
s.arrow([(1820, 405), (1820, 585)], label="“yes, but…”", label_at=(1820, 470))
s.arrow([(2020, 382), (2020, 576)])
s.arrow([(2105, 610), (2145, 610), (2145, 240), (2100, 240), (2100, 175)], label="order saved", label_at=(2125, 440))
(HERE / "process-flow.svg").write_text(s.render())

# ======================= 2. ARCHITECTURE =======================
a = SVG(1560, 710)
for x, label in [(120, "People"), (365, "Interfaces"), (735, "Core"), (1110, "AI models"), (1405, "Data")]:
    a.add(f'<text x="{x}" y="82" text-anchor="middle" font-family="{FONT}" font-size="12" font-weight="700" '
          f'letter-spacing="1.5" fill="{MUTED}">{label.upper()}</text>')

for y, lines in [(175, ["Sales team"]), (265, ["Sales manager"]), (520, ["Finance team"])]:
    a.box(120, y, 160, 52, lines, fill=GREEN_BG, stroke=GREEN, r=26)
a.box(365, 220, 190, 84, ["Web app", "Streamlit · sign-in", "inbox · approvals"])
a.box(365, 370, 190, 64, ["Worker", "tries again after failures"])
a.box(365, 520, 190, 84, ["Finance's agent", "another team,", "no access to our code"], stroke=BROWN, dash="5 4")

a.group(545, 115, 380, 480, "Orchestrator (LangGraph)", "#f7faff", BLUE)
steps = [(180, ["1 · Reader", "email → checked list of needs"]),
         (262, ["2 · Pricer", "catalogue, discounts, dates; no AI"]),
         (344, ["3 · Writer", "AI for the tone, code for the facts"]),
         (426, ["4 · Approval", "pauses until a person decides"]),
         (508, ["5 · Reply Reader", "only a clear yes becomes an order"])]
for y, lines in steps:
    a.box(735, y, 310, 56, lines, stroke=BLUE)
for (y1, _), (y2, _) in zip(steps, steps[1:]):
    a.arrow([(735, y1 + 28), (735, y2 - 30)])
a.text(735, 566, ["progress is saved after every step"], size=12, color=MUTED)

a.box(735, 650, 310, 60, ["A2A server", "agent card · partner keys · price only"], stroke=BLUE)

a.group(1000, 150, 220, 330, "Sentinel gateway", "#fbfaf4", GOLD)
a.box(1110, 225, 186, 74, ["Protection", "hides private details,", "refuses attacks"], stroke=GOLD)
a.box(1110, 325, 186, 60, ["Groq", "gpt-oss-20b, the default"], stroke=GOLD)
a.box(1110, 415, 186, 60, ["Google Gemini", "backup"], stroke=GOLD, dash="5 4")

a.box(1405, 262, 230, 90, ["Catalogue", "products · discounts", "delivery prices"], stroke=INK)
a.box(1405, 490, 230, 160, ["PostgreSQL", "requests · saved progress", "decisions · outbox", "orders"], stroke=INK)
a.box(1110, 650, 220, 60, ["Exam", "32 emails, 30 replies"], stroke=GOLD, dash="5 4")
a.box(1405, 650, 230, 60, ["Exam results", "in git, checked on every push"], fill="#fafafa", stroke=LINE)

a.arrow([(200, 175), (235, 175), (235, 205), (268, 205)])
a.arrow([(200, 265), (235, 265), (235, 235), (268, 235)])
a.arrow([(200, 520), (268, 520)])
a.arrow([(460, 220), (543, 220)])
a.arrow([(460, 370), (543, 370)])
a.arrow([(365, 562), (365, 650), (578, 650)], label="A2A", label_at=(470, 650))
# From the A2A server up the left side, to the same Pricer.
a.arrow([(610, 620), (610, 608), (562, 608), (562, 262), (578, 262)])
# The three steps that use an AI share one line to Sentinel.
for y in (180, 344, 508):
    a.add(f'<path d="M 890,{y} L 962,{y}" stroke="{INK}" stroke-width="1.6"/>')
a.add(f'<path d="M 962,180 L 962,508" stroke="{INK}" stroke-width="1.6"/>')
a.arrow([(962, 225), (998, 225)])
a.arrow([(1110, 262), (1110, 293)])
a.arrow([(1110, 355), (1110, 383)], dashed=True)
a.arrow([(890, 262), (908, 262), (908, 100), (1405, 100), (1405, 215)], label="prices", label_at=(1200, 100))
a.arrow([(925, 550), (1288, 550)], label="every step, decision and email", label_at=(1105, 550))
a.arrow([(1220, 650), (1288, 650)])
(HERE / "architecture.svg").write_text(a.render())
print("written")
