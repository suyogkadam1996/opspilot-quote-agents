# Customer brief: OakRoom Furniture

OakRoom Furniture is a fictional shop that sells furniture to hotels, cafés and offices.
All data in this project is made up.

## The customer

Three people in the sales team answer about 40 price requests a day by email. Tom writes
the quotes. Nina, the sales manager, approves each one before it goes out.

## The problem

For every email, Tom reads the request, looks up each product, calculates the discount and
delivery, writes the quote, and waits for Nina. So:

1. **Answers are slow.** A quote takes about four hours, and some customers buy elsewhere.
2. **Mistakes cost money.** Old prices and wrong discounts reach customers.
3. **Missing details cause long email chains**, or a guess that turns out wrong.
4. **Requests get lost** when somebody is ill or a system is down.
5. **Finance asks Tom for prices too**, because only he knows the rules.

## What they asked for

A system that prepares the whole quote and lets Nina approve it with one click. It should ask
the customer when something is missing. Finance should be able to get the same prices without
asking Tom.

## How we measure success

| Goal | Target |
|---|---|
| Time from the email to a quote that is ready for approval | under 2 minutes |
| Products, quantities, dates and places read correctly | at least 95% |
| Prices and totals that match the catalogue and discount rules | 100% |
| Missing details where the system asks instead of guessing | at least 95% |
| Quotes sent without a person's approval | 0 |
| Requests lost when an AI or a service fails | 0 |

## Limits

- Free services only, and made-up data only. No real emails are sent.
- Free AI plans allow few requests a day, so each quote should need few AI calls.

## Not included

Payments, invoices, and changing prices or stock in the shop's own systems.
