# ADR 0009: A web app with three roles, and one private office per visitor

**Status:** accepted · **Date:** 2026-12-25

## Context

The command line shows that the system works, but the sales team needs pages, and visitors should be
able to try everything in a minute. The demo is public: strangers type text into it, and they share
one small free AI allowance.

## Decision

1. A Streamlit app with three roles: sales sees the inbox, the manager decides, finance asks the
   pricing agent. The name in each decision comes from the signed-in user.
2. The pages use the same Orchestrator as the command line. There is no second way to approve.
3. Every visit gets its own number, and a visitor sees only the requests with this number.
4. A new visitor finds one prepared request on the manager's desk. It takes the normal route, but
   its two AI answers are written in advance, so it costs no AI call.
5. On the finance page, both agents run in one program and talk over A2A in memory, because free
   hosting starts only one program.
6. Text from customers and visitors is always shown as plain text, never as formatting or links.
7. At most 20 AI actions per visit.
8. Online, the app starts Sentinel as a second program on the same computer, from one exact version of
   its repository, with its own database on the same server. So every AI call is still protected,
   although free hosting starts only one program.

## Consequences

**Good**
- Visitors can't read each other's text or approve each other's quotes.
- All roles can be tried without typing a password.

**Trade-offs**
- After reloading the page, a visitor starts with a new office.
- The limit per visit can be avoided by reloading. Sentinel's daily budget is the real limit.
- The demo passwords are public. A real installation needs its own accounts or the company's
  single sign-on.
- Visits are deleted a week after the last click, but only when the app starts.
