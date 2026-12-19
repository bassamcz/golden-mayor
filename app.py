"""Golden Mayor on one local page: ask a question, get the number, a chart when there are several rows, and the SQL behind it.

  .venv/bin/python app.py          then open http://127.0.0.1:8767   (PORT=9000 for another port)
  .venv/bin/python app.py check    opens your data and runs every metric once, so a person can confirm each number. No AI.

Uses my-data/config.yaml when it exists (your database and your definitions, see INSTALL-WITH-AI.md), else the sample shop.
The agent is the one the eval measured, see agent.py. Charts are drawn afterwards from the rows of its last query.
"""
import html
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import yaml

import agent
import chart
import llm
import metrics as metrics_mod

HERE = os.path.dirname(os.path.abspath(__file__))
MINE = os.path.join(HERE, "my-data")  # git ignores it
SAMPLE = os.path.join(HERE, "data", "sample.duckdb")
STATE = os.path.join(HERE, "data", "settings.json")
AIS = {"claude-code": "Claude Code", **llm.NAMES}
MAX_ROWS, SQL_SECONDS, TABLE_ROWS = 5000, 60, 500
ONE = threading.Lock()  # one question at a time: one database connection, one AI
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
EXAMPLES = ["What was revenue last month?", "Orders per month in 2026", "Which categories have the highest return rate?"]


# ---------- the data ----------

def quote(s):
    return s.replace("'", "''")


def open_target(target, timezone="UTC"):
    """Your database, read-only: a postgresql:// address, a DuckDB or SQLite file, or a folder of CSV or Parquet files."""
    con = duckdb.connect()
    target = os.path.expanduser(target)
    path = os.path.join(MINE, target)  # an absolute path stays as it is
    try:
        if re.match(r"postgres(ql)?://", target):
            if re.match(r"\w+://[^/@]*:[^/@]*@", target):
                raise ValueError("Leave the password out of the address and set PGPASSWORD instead.")
            con.execute("INSTALL postgres; LOAD postgres")
            con.execute(f"ATTACH '{quote(target)}' AS db (TYPE postgres, READ_ONLY)")
        elif os.path.isdir(path):
            for f in sorted(os.listdir(path)):
                if f.lower().endswith((".csv", ".parquet")):
                    name = re.sub(r"\W+", "_", os.path.splitext(f)[0].lower())
                    con.execute(f"CREATE TABLE \"{name}\" AS SELECT * FROM '{quote(os.path.join(path, f))}'")
        elif os.path.isfile(path):
            kind = ""
            if not path.endswith(".duckdb") and open(path, "rb").read(15) == b"SQLite format 3":
                con.execute("INSTALL sqlite; LOAD sqlite")
                kind = "TYPE sqlite, "
            con.execute(f"ATTACH '{quote(path)}' AS db ({kind}READ_ONLY)")
        else:
            raise ValueError(f"There is no database at {target}.")
        if con.execute("SELECT count(*) FROM duckdb_databases() WHERE database_name = 'db'").fetchone()[0]:
            con.execute("USE db")
    except duckdb.Error as e:  # DuckDB repeats the address, which can hold a login: never pass that on
        raise ValueError(f"The database did not open ({type(e).__name__}). Check the address, the login and that it is running.") from None
    con.execute(f"SET TimeZone = '{quote(timezone)}'")
    return lock(con)


def lock(con):
    """SQL the AI writes can read the tables and nothing else on this computer."""
    con.execute("SET memory_limit = '2GB'")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


class Data:
    """Where the rows and the definitions come from, and what to call them on the page."""

    def __init__(self):
        config = os.path.join(MINE, "config.yaml")
        self.mine = os.path.isfile(config)
        cfg = (yaml.safe_load(open(config)) or {}) if self.mine else {}
        self.simulated = False
        if self.mine:
            agent.LAYER, agent.BUSINESS = MINE, cfg.get("business") or "a company"
            self.name = cfg.get("name") or "your data"
            self.con = open_target(str(cfg.get("database") or ""), cfg.get("timezone") or "UTC")
        else:
            if not os.path.exists(agent.DB):
                agent.DB, self.simulated = SAMPLE, True
            if not os.path.exists(agent.DB):
                raise SystemExit("There is no data yet. Run ./start.sh, or .venv/bin/python sample_data.py")
            self.name = "a simulated clothing shop" if self.simulated else "thelook, Google's sample clothing shop"
            self.con = lock(agent.connect())
        agent.GLOSSARY = agent.METRICS_FROM = "openmetadata" if os.environ.get("METRICS") == "openmetadata" and not self.mine else "files"
        agent.METRICS = True

    def metric(self, name):
        return next((m for m in metrics_mod.load(agent.METRICS_FROM, agent.LAYER) if m["name"] == name), {})

    def confirmed(self, m):
        """On your own data a metric is certified only after a person put their name on it. The sample's are confirmed."""
        return not self.mine or bool(m.get("confirmed_by"))


def run_select(con, sql, limit=MAX_ROWS):
    """(columns, rows). One SELECT, stopped after SQL_SECONDS."""
    found = con.extract_statements(sql)
    if len(found) != 1 or found[0].type != duckdb.StatementType.SELECT:
        raise ValueError("Only one SELECT is allowed.")
    with limited(con):
        cur = con.execute(sql)
        return [d[0] for d in cur.description], cur.fetchmany(limit)


class limited:
    def __init__(self, con):
        self.timer = threading.Timer(SQL_SECONDS, con.interrupt)

    def __enter__(self):
        self.timer.start()

    def __exit__(self, *a):
        self.timer.cancel()


# ---------- one question ----------

def ask(data, question, client=None, width=720):
    """The agent answers, then the rows of its last query are drawn. Nothing here changes what the agent is told."""
    last = {}

    def run(con, name, args, by_name):
        """Same tools as agent.run_tool. It also notes which one ran last, and refuses SQL that is not one SELECT."""
        if name != "query_metric":
            try:
                found = con.extract_statements(args.get("sql", ""))
            except duckdb.Error:
                found = None  # run_tool gives the model the real error
            if found is not None and (len(found) != 1 or found[0].type != duckdb.StatementType.SELECT):
                return args.get("sql", ""), False, "SQL error: only one SELECT is allowed."
        with limited(con):
            sql, ok, text = agent.run_tool(con, name, args, by_name)
        if ok:
            last.update(tool=name, args=dict(args))
        return sql, ok, text

    sql, answer = agent.ask(question, client=client, con=data.con, run=run)
    answer = re.sub(r"\*\*|`", "", answer).replace("\u2014", ", ").strip()
    if answer == "Refused." or answer.startswith("Gave up") or not (sql or answer):
        raise ValueError("The AI did not get to an answer. Ask it in other words, or ask for less at once.")
    if not sql:
        return {"answer": answer, "said_only": "The AI looked nothing up for this, so any number in it has no source."}
    cols, rows = run_select(data.con, sql)
    return {"answer": answer, "sql": sql} | present(data, question, last, cols, rows, width)


def present(data, question, last, cols, rows, width):
    """Where the number comes from, and its chart. All of it from the metric's definition and the rows."""
    unit, only, title, source = "", None, question, {"kind": "ai", "text": "No certified metric was used for this, so check the SQL before you rely on it."}
    if last.get("tool") == "query_metric":
        a, m = last["args"], data.metric(last["args"]["metric"])
        unit = {"DOLLARS": "$", "PERCENTAGE": "%"}.get(m.get("unit"), m.get("custom_unit") or "")
        if "base" in cols and "current" in cols:
            only = "value"
            unit = "%" if a.get("change", "percent") == "percent" else unit
        title = describe(a, bool(only))
        source = ({"kind": "certified", "text": f"{words(m['name']).capitalize()}: {m['description']}"} if data.confirmed(m)
                  else {"kind": "draft", "text": f"Nobody has confirmed this definition yet. {words(m['name']).capitalize()}: {m['description']}"})
    show = chart.pick(cols, rows, unit, title, only)
    if len(rows) == MAX_ROWS:
        show = {"kind": "table", "title": title, "note": f"More than {MAX_ROWS:,} rows. Ask for a summary to get a chart.", "panels": []}
    small = 2 if len(show["panels"]) > 1 and all("range" in p for p in show["panels"]) and width >= 640 else 1
    pictures = [{"title": p["title"], "svg": chart.svg(p, (width - 24 * (small - 1)) // small)} for p in show["panels"]]
    table = [[chart.fmt(chart.number(v), unit if c == "value" else "") if chart.number(v) is not None and k == "measure" else chart.text(v) for v, c, k in zip(r, cols, chart.kinds(cols, rows))] for r in rows[:TABLE_ROWS]]
    return {"source": source, "show": {"kind": show["kind"], "title": show["title"], "note": show["note"], "tiles": show.get("tiles", []), "name": show.get("name", ""), "charts": pictures, "small": small > 1},
            "table": {"cols": [words(c) for c in cols], "numeric": [k == "measure" for k in chart.kinds(cols, rows)], "rows": table, "total": len(rows)}}


def words(name):
    return name.replace("_", " ")


def describe(a, change):
    """A title from what the AI chose: Revenue by month, last month, country: Germany."""
    s = f"Change in {words(a['metric'])}" if change else words(a["metric"]).capitalize()
    if a.get("group_by"):
        s += " by " + " and ".join(words(d) for d in a["group_by"])
    period, filters = a.get("period", "all_time"), a.get("filters") or []
    if change:
        swapped = {f["dimension"]: f["values"] for f in a.get("compare_filters") or []}
        now = [f["values"] for f in filters if f["dimension"] in swapped]
        before = a.get("compare_period") or period
        s += f", {words(before)} to {words(period)}" if before != period else ""
        s += "".join(f", {', '.join(map(str, b))} to {', '.join(map(str, n))}" for b, n in zip(swapped.values(), now))
        filters = [f for f in filters if f["dimension"] not in swapped]
        period = "all_time" if before != period else period
    if period != "all_time":
        s += ", " + words(period)
    for f in filters:
        s += f", {words(f['dimension'])}: {', '.join(map(str, f['values'][:3]))}{' and more' if len(f['values']) > 3 else ''}"
    return s


# ---------- the AI ----------

def settings():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def save_settings(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(d, f)


def keychain(*args, stdin=None):
    return subprocess.run(["security", *args], input=stdin, capture_output=True, text=True)


def key_for(ai):
    """Only this app's own Keychain entry counts, or an environment variable. Never another app's key."""
    if os.environ.get(llm.KEYS[ai]):
        return os.environ[llm.KEYS[ai]]
    if sys.platform == "darwin":
        r = keychain("find-generic-password", "-s", "golden-mayor", "-a", llm.KEYS[ai], "-w")
        if r.returncode == 0:
            return r.stdout.strip()
    return ""


def save_key(ai, key):
    """Over stdin, so the key never shows up in the list of running programs."""
    r = keychain("-i", stdin=f'add-generic-password -U -s golden-mayor -a {llm.KEYS[ai]} -w "{key}"\n')
    if r.returncode or r.stderr.strip():
        raise ValueError("The Keychain did not take the key. Is it locked?")


def claude_signed_in():
    """None: not installed. Only yes or no is read, the rest names the person's account."""
    if not shutil.which("claude"):
        return None
    try:
        r = subprocess.run(["claude", "auth", "status", "--json"], capture_output=True, text=True, timeout=10)
        return bool(json.loads(r.stdout).get("loggedIn"))
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return True  # an older version that cannot say: the connection test will


def use(ai, key=None):
    """Point the agent at this AI. Returns its client, None for Claude Code."""
    agent.PROVIDER, agent.MODEL = ai, agent.MODELS[ai]
    if ai == "claude-code":
        return None
    key = key or key_for(ai)
    if not key:
        raise ValueError(f"There is no {llm.NAMES[ai]} key. Connect it again.")
    return llm.client(ai, key)


def plain(ai, e, key=None):
    """The real reason in one sentence."""
    import anthropic
    return llm.explain(ai, e, key or key_for(ai)) if isinstance(e, anthropic.AnthropicError) and ai in llm.NAMES else str(e)


def connect(data, ai, key):
    """Saved only after the AI ran one query here and read the result back."""
    if ai not in AIS:
        raise ValueError("Pick one first.")
    if key:
        if not re.fullmatch(r"[\w.=:/+~%@|-]{8,2000}", key, re.ASCII):
            raise ValueError("This does not look like a key. Copy it again, without spaces.")
        if sys.platform != "darwin":
            raise ValueError(f"Only a Mac can keep the key for you. Set {llm.KEYS[ai]} before you start the app.")
    n, ran = random.randint(1000, 9000), []

    def run(con, name, args, by_name):
        sql, ok, text = agent.run_tool(con, name, args, by_name)
        ran.append(ok and str(n + 1) in text)
        return sql, ok, text
    try:
        _, answer = agent.ask(f"This is a connection test. Use run_sql once with: SELECT {n} + 1 AS n. Then answer with only that number.", client=use(ai, key), con=data.con, run=run)
    except Exception as e:
        raise ValueError(f"Not connected. {plain(ai, e, key)}") from None
    if not any(ran) or str(n + 1) not in answer.replace(",", ""):
        raise ValueError(f"{AIS[ai]} answered, but did not read the database. Try again.")
    if key:
        save_key(ai, key)
    save_settings({"ai": ai})


# ---------- the page ----------

def esc(s):
    return html.escape(str(s))


def page(title, body):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)}</title>
<link rel="icon" href="/mayor.svg"><link rel="stylesheet" href="/app.css"></head><body><main>{body}</main><div class="land" aria-hidden="true"></div><div id="tip" hidden></div><script src="/app.js"></script></body></html>"""


def ask_page(data):
    ai = settings().get("ai")
    examples = "" if data.mine else '<div class="examples">' + "".join(f'<button type="button" class="plain">{esc(q)}</button>' for q in EXAMPLES) + "</div>"
    return page("Golden Mayor", f"""<header><img src="/mayor.svg" alt="" width="60" height="87"><div><h1>Ask your data</h1><p class="soft">Answers come from {esc(data.name)}.</p></div></header>
<form id="ask"><label class="sr" for="q">Your question</label><input id="q" name="q" autocomplete="off" data-1p-ignore data-lpignore="true" maxlength="500" required autofocus placeholder="What was revenue last month?"><button class="go">Ask</button></form>
{examples}<div id="state" role="status"></div><section id="out" hidden></section>
<footer>{esc(AIS[ai])} answers. <a href="/connect">Change</a></footer>""")


def connect_page():
    now, claude = settings().get("ai"), claude_signed_in()
    folder = HERE.replace(os.path.expanduser("~"), "~", 1)
    line = f"Set up Golden Mayor for my data: follow {folder}/INSTALL-WITH-AI.md"
    if claude:
        own = '<form class="ai row"><input type="hidden" name="ai" value="claude-code"><div><h2>Claude Code</h2><p class="soft">Signed in on this computer. No key, no API bill.</p></div><button class="go">Connect</button><p class="err" role="alert"></p></form>'
    elif claude is False:
        own = '<div class="row"><div><h2>Claude Code</h2><p class="soft">Found here, but not signed in. Run claude in a terminal, sign in, then reload this page.</p></div></div>'
    else:
        own = ""
    names = "".join(f'<label><input type="radio" name="ai" value="{k}" required{" checked" if k == now else ""}><span>{n}</span></label>' for k, n in llm.NAMES.items())
    keys = f"""<form class="ai"><fieldset><legend class="sr">Provider</legend>{names}</fieldset><label>Key<input type="password" name="key" autocomplete="off" spellcheck="false" placeholder="Paste it here, or leave empty to use a saved one"></label>
<p class="soft">Every question is billed by that provider. The key is kept in your Mac's Keychain.</p><p class="err" role="alert"></p><button class="{'plain' if own else 'go'}">Connect</button></form>"""
    back = '<p><a href="/">Back to your question</a></p>' if now else ""
    return page("Connect your AI", f"""<header><img src="/mayor.svg" alt="" width="60" height="87"><div><h1>{"Change your AI" if now else "Connect your AI"}</h1><p class="soft">It reads your question and looks up the answer. It is sent your definitions, the names of your tables and columns, and the rows it looks up.</p></div></header>
<section class="card"><h2>Let your own AI agent set it up</h2><p class="soft">Paste this line into it. It connects your database and writes your definitions with you.</p><div class="code"><code id="line">{esc(line)}</code><button type="button" class="plain" data-copy="line">Copy</button></div></section>
{f'<section class="card">{own}</section>' if own else ''}<section class="card">{f"<details><summary>Use an API key instead</summary>{keys}</details>" if own else f"<h2>Use an API key</h2>{keys}"}</section>{back}""")


class Handler(BaseHTTPRequestHandler):
    data = None

    def log_message(self, *a):
        pass

    def reply(self, body, ctype="text/html; charset=utf-8", code=200):
        body = body.encode()
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code=200):
        self.reply(json.dumps(obj), "application/json", code)

    def stranger(self):
        """Only this computer: another site must not reach the page through a made-up host name."""
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost")

    def do_GET(self):
        if self.stranger():
            return self.reply("forbidden", "text/plain", 403)
        files = {"/app.css": "text/css", "/app.js": "text/javascript", "/mayor.svg": "image/svg+xml"}
        if self.path in files:
            with open(os.path.join(HERE, "assets", self.path[1:])) as f:
                return self.reply(f.read(), files[self.path] + "; charset=utf-8")
        if self.path == "/":
            return self.reply(ask_page(self.data) if settings().get("ai") in AIS else connect_page())
        if self.path == "/connect":
            return self.reply(connect_page())
        self.reply('<p>This page does not exist. <a href="/">Ask a question</a></p>', code=404)

    def do_POST(self):
        if self.stranger() or (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            return self.reply("forbidden", "text/plain", 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            a = json.loads(self.rfile.read(n)) if 0 < n < 20_000 else None
            assert isinstance(a, dict)
        except (ValueError, AssertionError):
            return self.json({"error": "Send a JSON object."}, 400)
        if not ONE.acquire(blocking=False):
            return self.json({"error": "Another question is still running. Wait for it, then ask again."}, 409)
        ai = settings().get("ai")
        try:
            if self.path == "/api/connect":
                connect(self.data, a.get("ai"), str(a.get("key") or "").strip())
                return self.json({"ok": True})
            if self.path == "/api/ask":
                question = " ".join(str(a.get("question") or "").split())[:500]
                if not question:
                    raise ValueError("Type a question first.")
                if ai not in AIS:
                    raise ValueError("No AI is connected yet. Reload this page.")
                width = a["width"] if isinstance(a.get("width"), int) else 720
                return self.json(ask(self.data, question, use(ai), max(300, min(width, 1200))))
            self.json({"error": "This does not exist."}, 404)
        except ValueError as e:
            self.json({"error": str(e)}, 400)
        except Exception as e:  # the page keeps running and says why
            if not isinstance(e, RuntimeError):
                traceback.print_exc()
            self.json({"error": plain(ai, e)[:400]}, 500)
        finally:
            ONE.release()


# ---------- check your definitions ----------

def check(data):
    """Every metric once: its number for all time and by each dimension. A person compares these with numbers they trust."""
    layer = metrics_mod.load(agent.METRICS_FROM, agent.LAYER)
    print(f"Data: {data.name}\nTables:\n  " + agent.schema_text(data.con).replace("\n", "\n  "))
    bad = waiting = 0
    for m in layer:
        unit = {"DOLLARS": "$", "PERCENTAGE": "%"}.get(m.get("unit"), m.get("custom_unit") or "")
        try:
            value = run_select(data.con, metrics_mod.build_sql(m))[1]
            for d in metrics_mod.dimensions_of(m):
                run_select(data.con, metrics_mod.build_sql(m, group_by=[d], limit=5))
            shown = chart.fmt(chart.number(value[0][0]), unit) if value else "no rows"
        except Exception as e:
            bad += 1
            print(f"\nPROBLEM  {m['name']}: {str(e).splitlines()[0]}")
            continue
        ok = data.confirmed(m)
        waiting += not ok
        who = f", confirmed by {m['confirmed_by']}" if m.get("confirmed_by") else ""
        print(f"\n{'ok      ' if ok else 'CONFIRM '} {m['name']} = {shown}{who}\n          {m['description']}")
    print(f"\n{len(layer)} metrics: {bad} with a problem, {waiting} waiting for a person to confirm.")
    return not bad


def main():
    data = Data()
    if sys.argv[1:] == ["check"]:
        sys.exit(0 if check(data) else 1)
    Handler.data = data
    port = int(os.environ.get("PORT", 8767))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        sys.exit(f"Port {port} is in use. Try PORT={port + 1} .venv/bin/python app.py")
    print(f"Golden Mayor: http://127.0.0.1:{port}   (answers from {data.name}; Ctrl+C stops it)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
