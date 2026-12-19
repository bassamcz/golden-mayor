"""golden-mayor v1: question in, SQL and answer out.

Claude gets the full schema in the system prompt and one tool, run_sql.
When SQL fails, Claude sees the error and tries again, up to MAX_ERRORS times.
"""
import json
import os
import sys
import tempfile
import time

import subprocess

import anthropic
import duckdb

# PROVIDER=deepseek runs the same loop on DeepSeek's Anthropic-compatible endpoint (comparison row).
# PROVIDER=agy runs Gemini through Google's Antigravity CLI (`agy`, signed in), one structured reply per turn.
# PROVIDER=grok runs Grok or GPT through the Grok Build CLI (`grok`, signed in), one JSON reply per turn.
# PROVIDER=claude-code (signed in), openai and gemini are for the page (app.py). The eval has not measured them.
MODELS = {"anthropic": "claude-sonnet-5-5", "deepseek": "deepseek-flash", "agy": "gemini-4-neon-medium", "grok": "grok-4.7",
          "claude-code": "sonnet", "openai": "gpt-6.2-sol", "gemini": "gemini-helium"}
PROVIDER = os.environ.get("PROVIDER", "anthropic")
MODEL = os.environ.get("MODEL") or MODELS.get(PROVIDER, "claude-sonnet-5-5")
MAX_ERRORS = 3   # failed SQL attempts before we give up on a question
MAX_TURNS = 8    # hard stop for the loop, whatever happens
GLOSSARY = os.environ.get("GLOSSARY", "")  # "1" = glossary.md as plain text, "openmetadata" = live from OpenMetadata, "files" = same prompt without it
METRICS_FROM = os.environ.get("METRICS", "")  # "openmetadata" = live, "files" = metrics.yaml
METRICS = METRICS_FROM in ("openmetadata", "files")  # certified metrics + query_metric tool
LAYER = os.path.dirname(os.path.abspath(__file__))  # the folder "files" reads glossary.md and metrics.yaml from
BUSINESS = "an e-commerce company"
GLOSSARY_FILE = os.path.join(os.path.dirname(__file__), "glossary.md")
DB = os.path.join(os.path.dirname(__file__), "data", "thelook.duckdb")

RUN_SQL = {
    "name": "run_sql",
    "description": "Run one DuckDB SELECT query against the database and return up to 50 result rows.",
    "input_schema": {
        "type": "object",
        "properties": {"sql": {"type": "string", "description": "A single DuckDB SQL SELECT query."}},
        "required": ["sql"],
        "additionalProperties": False,
    },
    "strict": True,
}


def query_metric_tool(metrics):
    return {
        "name": "query_metric",
        "description": "Get the official number for a certified metric. The SQL is fixed by the company; you only choose "
                       "the metric, how to group and filter it, the period, order and limit. Returns the rows and the SQL used.",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string", "enum": [m["name"] for m in metrics]},
                "group_by": {"type": "array", "items": {"type": "string"}, "description": "Dimension names to split by."},
                "filters": {"type": "array", "description": "Keep rows whose dimension equals one of the values. "
                            "Months are written YYYY-MM, e.g. 2026-11; years as 2025.",
                            "items": {"type": "object", "additionalProperties": False, "required": ["dimension", "values"],
                                      "properties": {"dimension": {"type": "string"},
                                                     "values": {"type": "array", "items": {"type": "string"}}}}},
                "period": {"type": "string", "enum": ["all_time", "last_month", "month_before_last", "last_30_days"],
                           "description": "For a calendar year, filter the year dimension instead."},
                "order": {"type": "string", "enum": ["none", "value_desc", "value_asc", "dimension"]},
                "limit": {"type": "integer", "description": "Max rows, e.g. 1 for 'the top one'."},
                "compare_period": {"type": "string", "enum": ["all_time", "last_month", "month_before_last", "last_30_days"],
                                   "description": "Compare against this base period (growth, change). Rows then hold "
                                                  "value = change, plus current and base."},
                "compare_filters": {"type": "array", "description": "Compare against a base where these filters replace "
                                    "the same-dimension filters, e.g. year 2024 as base for year 2025.",
                                    "items": {"type": "object", "additionalProperties": False, "required": ["dimension", "values"],
                                              "properties": {"dimension": {"type": "string"},
                                                             "values": {"type": "array", "items": {"type": "string"}}}}},
                "change": {"type": "string", "enum": ["percent", "absolute"], "description": "How to express the change."},
            },
            "required": ["metric"],
            "additionalProperties": False,
        },
    }


def make_client():
    if PROVIDER in CLI_CALLS:
        return None  # the CLI signs in by itself
    if PROVIDER in ("openai", "gemini"):
        import llm
        return llm.client(PROVIDER, os.environ[llm.KEYS[PROVIDER]])
    if PROVIDER != "deepseek":
        key = os.environ.get("ANTHROPIC_API_KEY") or subprocess.run(
            ["security", "find-generic-password", "-s", "anthropic", "-w"], capture_output=True, text=True
        ).stdout.strip()  # macOS Keychain item "anthropic"
        return anthropic.Anthropic(api_key=key or None)
    key = os.environ.get("DEEPSEEK_API_KEY") or subprocess.run(
        ["security", "find-generic-password", "-s", "Deepseek", "-w"], capture_output=True, text=True
    ).stdout.strip()  # macOS Keychain item "Deepseek"
    return anthropic.Anthropic(api_key=key, base_url="https://api.deepseek.com/anthropic")


def claude_only():
    """Request fields only Anthropic's own API is documented to support."""
    if PROVIDER != "anthropic":
        return {}
    return {
        "output_config": {"effort": "medium"},
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",  # if Sonnet refuses, the API retries on a fallback model
    }


def glossary_text():
    if GLOSSARY == "openmetadata":
        import openmetadata_glossary
        return openmetadata_glossary.glossary_text()
    if GLOSSARY == "files":
        import openmetadata_glossary
        return openmetadata_glossary.prompt_text(openmetadata_glossary.parse_glossary_md(LAYER))
    return open(GLOSSARY_FILE).read()


def connect():
    con = duckdb.connect(DB, read_only=True)  # read-only: the agent cannot change data
    con.execute("SET TimeZone = 'UTC'")       # match BigQuery month boundaries
    return con


def schema_text(con):
    rows = con.execute(
        "SELECT CASE WHEN table_schema = current_schema() THEN table_name ELSE table_schema || '.' || table_name END, "
        "column_name, data_type FROM information_schema.columns WHERE table_catalog = current_database() "
        "ORDER BY table_name, ordinal_position"
    ).fetchall()
    tables = {}
    for table, column, dtype in rows:
        tables.setdefault(table, []).append(f"{column} {dtype}")
    return "\n".join(f"{t}({', '.join(cols)})" for t, cols in tables.items())


def system_prompt(con, metrics=None):
    certified = (
        "\n\nCertified metrics (the company's official numbers):\n" + __import__("metrics").catalog_text(metrics)
        + "\nWhen a certified metric answers the question, you must answer with query_metric, and your last "
        "tool call must be the query_metric call whose rows are exactly the answer. Do not rewrite a certified "
        "metric in your own SQL, and do not do arithmetic on its results yourself: for growth or change "
        "between periods use compare_period or compare_filters. Use run_sql only when no certified metric fits."
    ) if metrics else ""
    return (
        f"You answer business questions about {BUSINESS} by querying its DuckDB database.\n"
        "Use the run_sql tool to get the data. Never guess a number you did not query.\n"
        "If a query fails, read the error, fix the SQL and try again.\n"
        "Your final query must return exactly the answer: only the rows and columns the question asks for, "
        "nothing extra. Explore with other queries first if you need to.\n"
        "When you have the result, reply with a short plain-English answer.\n\n"
        f"Database schema:\n{schema_text(con)}"
        + (f"\n\n{glossary_text()}" if GLOSSARY else "")
        + certified
    )


def run_sql(con, sql):
    """Returns (ok, text) so the loop can count failures."""
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(50)
        return True, "\n".join([", ".join(cols)] + [", ".join(map(str, r)) for r in rows])
    except Exception as e:
        return False, f"SQL error: {e}"


def run_tool(con, name, tool_input, by_name):
    """Runs one tool call. Returns (sql, ok, text); sql is None when no query could be built."""
    if name == "query_metric":
        i = dict(tool_input)
        try:
            import metrics as metrics_mod
            sql = metrics_mod.build_sql(by_name[i.pop("metric")], **i)
        except (ValueError, KeyError, TypeError) as e:
            return None, False, f"query_metric error: {e}"
        ok, text = run_sql(con, sql)
        return sql, ok, (f"SQL used:\n{sql}\n\nRows:\n{text}" if ok else text)
    sql = tool_input.get("sql", "")
    ok, text = run_sql(con, sql)
    return sql, ok, text


def agy_call(prompt, schema, conversation=None):
    """One turn through Antigravity. Infrastructure failures raise, so they are never scored as wrong answers."""
    cmd = ["agy", "-p", prompt, "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(schema),
           "--disable-slash-commands", "--sandbox", "--print-timeout", "300s"]
    if conversation:
        cmd += ["--conversation", conversation]
    for attempt in range(3):
        # empty working folder: the agent has no files to read, so it can only answer through our tools
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=tempfile.mkdtemp(prefix="agy-"), timeout=360)
        try:
            out = json.loads(p.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            out = {}
        if out.get("status") == "SUCCESS" and isinstance(out.get("structured_output"), dict):
            return out["structured_output"], out["conversation_id"]
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"agy failed: {p.stderr[-300:] or p.stdout[-300:]}")


def grok_call(prompt, schema, conversation=None):
    """One turn through the Grok CLI. Signed in through Cursor it cannot enforce a JSON Schema, so the schema
    goes in the prompt and the reply is parsed here. Infrastructure failures raise, like agy_call."""
    cmd = ["grok", "-p", prompt + "\n\nReply with one JSON object matching this schema and nothing else:\n" + json.dumps(schema),
           "-m", MODEL, "--reasoning-effort", "medium", "--output-format", "json", "--tools", "",
           "--disable-web-search", "--no-memory", "--no-subagents", "--no-plan", "--max-turns", "1"]
    if conversation:
        cmd += ["--resume", conversation]
    for attempt in range(3):
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=tempfile.mkdtemp(prefix="grok-"), timeout=360)
        try:
            out = json.loads(p.stdout[p.stdout.index("{"):])
        except ValueError:
            out = {}
        if out.get("subtype") == "success":
            text = out.get("result", "")
            try:  # the first {...} in the reply; a reply that is not JSON is the model's mistake, not ours
                reply = json.loads(text[text.index("{"):text.rindex("}") + 1])
            except ValueError:
                reply = {"action": "invalid"}
            return reply if isinstance(reply, dict) else {"action": "invalid"}, out["session_id"]
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"grok failed: {p.stderr[-300:] or p.stdout[-300:]}")


def claude_code_call(prompt, schema, conversation=None):
    """One turn through Claude Code on its own sign-in: none of its tools, settings or memory, and nothing saved.
    `conversation` is the text so far, so there is no session to resume."""
    talk = (conversation + "\n\n" if conversation else "") + prompt
    cmd = ["claude", "-p", "--system-prompt", "Follow the instructions in the message. Reply with one JSON action.", "--tools", "",
           "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
           "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(schema)]
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}  # never an API bill
    with tempfile.TemporaryDirectory(prefix="claude-") as cwd:
        p = subprocess.run(cmd, input=talk, capture_output=True, text=True, cwd=cwd, env=env, timeout=240)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        out = {}
    reply = out.get("structured_output")
    if not isinstance(reply, dict):
        raise RuntimeError(f"Claude Code did not answer: {str(out.get('result') or p.stderr or 'no reason given').strip()[:300]}")
    return reply, talk + "\n\nYour action: " + json.dumps(reply)


CLI_CALLS = {"agy": agy_call, "grok": grok_call, "claude-code": claude_code_call}


def ask_agy(question, con, system, metrics, by_name, run=run_tool):
    """Same prompt, tools and limits as ask(); only the transport differs (these CLIs have no tool-use API)."""
    actions = ["run_sql", "answer"] + (["query_metric"] if metrics else [])
    schema = {"type": "object", "required": ["action"], "properties": {
        "action": {"type": "string", "enum": actions},
        "sql": {"type": "string", "description": "For run_sql: " + RUN_SQL["input_schema"]["properties"]["sql"]["description"]},
        "answer": {"type": "string", "description": "For answer: the short plain-English answer."}}}
    if metrics:
        schema["properties"]["query_metric"] = query_metric_tool(metrics)["input_schema"]
    prompt = (system + "\n\nYou cannot run anything yourself and you have no files. Each reply is one JSON action: "
              "run_sql with `sql` (" + RUN_SQL["description"] + ")"
              + (", query_metric with its arguments in `query_metric` (" + query_metric_tool(metrics)["description"] + ")" if metrics else "")
              + ", or answer with `answer` when you are done. The result of each action comes in the next message."
              f"\n\nQuestion: {question}")
    last_good_sql, errors, conversation = None, 0, None
    for _ in range(MAX_TURNS):
        reply, conversation = CLI_CALLS[PROVIDER](prompt, schema, conversation)
        if reply.get("action") == "answer":
            return last_good_sql, reply.get("answer", "")
        name = reply.get("action")
        if name not in actions:
            errors += 1
            if errors >= MAX_ERRORS:
                return last_good_sql, f"Gave up after {errors} failed steps."
            prompt = "That was not one valid JSON action. Next action?"
            continue
        sql, ok, text = run(con, name, reply.get(name) or {} if name == "query_metric" else reply, by_name)
        if ok:
            last_good_sql = sql
        else:
            errors += 1
            if errors >= MAX_ERRORS:
                return last_good_sql, f"Gave up after {errors} failed queries."
        prompt = f"Result of {name}:\n{text}\n\nNext action?"
    return last_good_sql, "Gave up: too many steps."


def ask(question, client=None, con=None, run=run_tool):
    """Returns (sql, answer). sql is the last query that ran without error, or None.
    run is called for every tool call; app.py passes its own to see which tool gave the answer."""
    client = client or make_client()
    con = con or connect()
    metrics, by_name = None, {}
    if METRICS:
        import metrics as metrics_mod
        metrics = metrics_mod.load(METRICS_FROM, LAYER)
        by_name = {m["name"]: m for m in metrics}
    system = system_prompt(con, metrics)
    if PROVIDER in CLI_CALLS:
        return ask_agy(question, con, system, metrics, by_name, run)
    tools = [RUN_SQL] + ([query_metric_tool(metrics)] if metrics else [])
    messages = [{"role": "user", "content": question}]
    last_good_sql, errors = None, 0

    for _ in range(MAX_TURNS):
        response = (client.beta.messages if PROVIDER == "anthropic" else client.messages).create(
            model=MODEL,
            max_tokens=16000,
            system=system,
            tools=tools,
            messages=messages,
            **claude_only(),
        )
        if response.stop_reason == "refusal":
            return last_good_sql, "Refused."
        if response.stop_reason != "tool_use":
            answer = "".join(b.text for b in response.content if b.type == "text")
            return last_good_sql, answer

        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            sql, ok, text = run(con, block.name, block.input, by_name)
            if ok:
                last_good_sql = sql
            else:
                errors += 1
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": not ok})
        messages.append({"role": "user", "content": results})

        if errors >= MAX_ERRORS:
            return last_good_sql, f"Gave up after {errors} failed queries."

    return last_good_sql, "Gave up: too many steps."


if __name__ == "__main__":
    sql, answer = ask(" ".join(sys.argv[1:]) or "How many users are there?")
    print(f"SQL:\n{sql}\n\nAnswer:\n{answer}")
