# Set up Golden Mayor on someone's own data (instructions for your AI agent)

You are a coding agent (Claude Code, Codex, Cursor or similar) setting this up for the person you work with. At the end they ask
questions on a local page and get their own official numbers. For that you need **a database and their definitions**.

How to work:

- Ask one short question at a time. Offer a default so they can just say yes.
- Do the technical work yourself. Never ask them to edit a file.
- You write the SQL. They decide what it means. Never confirm a definition for them, and never guess one to get past a step.
- Never ask for a password or key in the chat, never write one to a file, never print one.
- Say before you connect anything private: the AI that answers is sent their definitions, the names of their tables and columns,
  and the rows it looks up. You see what you query too.
- Everything about their data goes into `my-data/`. Git ignores that folder.

## 1. Install

If this file is already on their computer, go to its folder and skip the clone.

```bash
git clone https://github.com/bassamcz/golden-mayor.git && cd golden-mayor
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m unittest discover tests
```

It needs Python 3.11 or newer. All tests must pass before you go on.

## 2. Connect the database

Ask: **where is the data?** It can be

- a Postgres address, with a login that can only read: `postgresql://reader@host/shop`
- a DuckDB or SQLite file
- a folder of CSV or Parquet files. Use this for anything else (BigQuery, Snowflake, a spreadsheet): export the tables they need.

Postgres has its password in `PGPASSWORD`, set by the person in the terminal where the app starts. An address with a password in it is refused.

Ask what the business is in a few words, and which time zone their reports use. Then write `my-data/config.yaml`:

```yaml
database: "postgresql://reader@host/shop"   # or a path. A relative path starts in my-data/
name: "Acme's shop database"                # shown on the page: "Answers come from ..."
business: "a company that sells bikes"      # the AI reads: "You answer business questions about ..."
timezone: "Europe/Prague"                   # where their day and month start
```

A different schema than the default one: write its tables as `schema.table` in the SQL.

## 3. Write the definitions with them

Read the tables first. Then ask: **which five numbers does your team argue about or ask for most?** Start with those. Five
confirmed metrics are worth more than thirty drafts.

For each number:

1. Look at the data behind it: which statuses exist, which dates, test rows, refunds, currencies, duplicates.
2. Ask the questions the data raises, one at a time. "Orders have a status Cancelled and Returned. Does revenue include them?"
   "Is a sale counted on the day it was ordered or paid?"
3. Write the metric and run it.
4. Tell them in plain words what it counts and what it leaves out, and show the number for a month they know. Ask:
   **does this match the number you trust?** If it does not, find out why before you go on.
5. Only when the person says yes, add `confirmed_by` with the name they give you and the date. Without it the page calls the metric a draft.

`my-data/metrics.yaml`:

```yaml
metrics:
  - name: revenue                 # one word, or words_joined_like_this
    domain: Sales
    description: Money from orders that were not cancelled and not returned, on the day they were ordered.
    unit: DOLLARS                 # DOLLARS, PERCENTAGE or COUNT. For anything else use custom_unit: "EUR", "days"
    sql: |
      SELECT {dimensions} ROUND(SUM(o.amount), 2) AS value
      FROM orders o JOIN customers c ON c.id = o.customer_id
      WHERE o.status NOT IN ('cancelled', 'returned') {filters}
      {group_by}
    time: o.created_at            # the date it belongs to. It gives the periods, month and year. Leave it out if there is none
    dimensions: {country: c.country, status: o.status}
    confirmed_by: Jana Novak, 2026-12-19
```

- The SQL is DuckDB's, for every kind of database.
- Keep `{dimensions}`, `{filters}` and `{group_by}` where they are. `{filters}` adds `AND ...`, so there must be a `WHERE`
  (`WHERE TRUE` if there is nothing to filter).
- The result column is called `value`.
- Join a dimension's table only when it cannot repeat rows. One order with three items counted three times is the most common mistake.

`my-data/glossary.md` holds the terms no metric covers, one line each, in exactly this form:

```markdown
- **Active customer**: a customer with at least one order in the last 90 days that was not cancelled.
```

`metrics.yaml` and `glossary.md` in the main folder are the sample shop's. Use them as examples. Never copy one over as the person's own definition.

## 4. Check it

```bash
.venv/bin/python app.py check
```

It runs every metric, alone and split by each dimension, without any AI. Each one says `ok`, `CONFIRM` (no person confirmed it yet) or
`PROBLEM`. Fix the problems. Read the numbers to the person once more.

## 5. Open the page and connect an AI

The app runs until it is stopped, so the person starts it in their own terminal:

```bash
.venv/bin/python app.py        # then open http://127.0.0.1:8767
```

The page asks which AI should answer. Claude Code, if it is signed in here, uses their own plan. An API key for Claude, OpenAI, Gemini or
DeepSeek is billed by that provider for every question, so that is their choice. They paste the key on the page, where it goes into the Mac's
Keychain. Not on a Mac: they set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` or `DEEPSEEK_API_KEY` before they start the app.

## 6. Try it with them

Ask three questions on the page whose answers they already know: one number, one by month, and one no metric covers. The last one must say
"SQL written by the AI". If a number is wrong, fix the definition, not the question.

Then tell them in a few lines: which metrics are confirmed and by whom, which are still drafts, which AI answers and what it is sent, and the
command to start the page. Say that answers marked "SQL written by the AI" need a look at the SQL, and that a changed table or a new status
means the definition has to be checked again.
