"""The page around the agent, with a scripted AI instead of a real one. No network, no key, a tiny database in memory."""
import json
import os
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import duckdb

import agent
import app
import llm
import metrics
import openmetadata_glossary

METRICS = """
domains: {}
metrics:
  - name: revenue
    domain: Sales
    description: Money in.
    unit: DOLLARS
    sql: SELECT {dimensions} SUM(amount) AS value FROM sales WHERE TRUE {filters} {group_by}
    time: day
    dimensions: {shop: shop}
"""


def scripted(*steps):
    """A client that plays back these tool calls, then the final text."""
    left = list(steps)

    def create(**k):
        s = left.pop(0)
        if isinstance(s, str):
            return types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text=s)])
        return types.SimpleNamespace(stop_reason="tool_use", content=[types.SimpleNamespace(type="tool_use", id="1", name=s[0], input=s[1])])
    return types.SimpleNamespace(messages=types.SimpleNamespace(create=create))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for target, values in ((agent, {"LAYER": self.dir.name, "GLOSSARY": "files", "METRICS": True, "METRICS_FROM": "files", "PROVIDER": "openai", "BUSINESS": "a shop"}),
                               (app, {"MINE": self.dir.name, "STATE": os.path.join(self.dir.name, "settings.json")})):
            p = mock.patch.multiple(target, **values)
            p.start()
            self.addCleanup(p.stop)
        self.write("metrics.yaml", METRICS)
        self.write("glossary.md", "- **Shop**: a place")
        self.write("sales.csv", "shop,day,amount\nPrague,2026-01-01,10\nBrno,2026-01-02,20\nPrague,2026-02-01,30\n")

    def write(self, name, text):
        with open(os.path.join(self.dir.name, name), "w") as f:
            f.write(text)

    def data(self, **cfg):
        self.write("config.yaml", json.dumps({"database": ".", "name": "my shop", "business": "a shop"} | cfg))
        return app.Data()


class Ask(Base):
    def test_rows_get_a_chart_and_one_number_does_not(self):
        data = self.data()
        a = app.ask(data, "by shop?", scripted(("query_metric", {"metric": "revenue", "group_by": ["shop"]}), "Prague leads."))
        self.assertEqual((a["show"]["kind"], len(a["show"]["charts"]), a["show"]["title"]), ("chart", 1, "Revenue by shop"))
        self.assertIn("Prague: $40", a["show"]["charts"][0]["svg"])
        a = app.ask(data, "total?", scripted(("query_metric", {"metric": "revenue"}), "60."))
        self.assertEqual((a["show"]["kind"], a["show"]["tiles"][0]["value"], a["show"]["charts"]), ("number", "$60.00", []))

    def test_the_label_follows_the_last_query_that_worked(self):
        data = self.data()
        metric, sql = ("query_metric", {"metric": "revenue"}), ("run_sql", {"sql": "SELECT shop, amount FROM sales"})
        self.assertEqual(app.ask(data, "q", scripted(metric, sql, "x"))["source"]["kind"], "ai")
        self.assertEqual(app.ask(data, "q", scripted(sql, metric, "x"))["source"]["kind"], "draft")
        self.assertEqual(app.ask(data, "q", scripted(metric, ("run_sql", {"sql": "SELECT nope"}), "x"))["source"]["kind"], "draft")

    def test_a_metric_is_certified_only_after_a_person_confirmed_it(self):
        self.write("metrics.yaml", METRICS + "    confirmed_by: Jana, 2026-12-19\n")
        self.assertEqual(app.ask(self.data(), "q", scripted(("query_metric", {"metric": "revenue"}), "x"))["source"]["kind"], "certified")

    def test_comparison_title(self):
        year = lambda y: [{"dimension": "year", "values": [y]}]
        self.assertEqual(app.describe({"metric": "revenue", "group_by": ["shop"], "filters": year("2025"), "compare_filters": year("2024")}, True), "Change in revenue by shop, 2024 to 2025")
        self.assertEqual(app.describe({"metric": "revenue", "period": "last_month", "compare_period": "month_before_last"}, True), "Change in revenue, month before last to last month")

    def test_sql_can_only_read_the_tables(self):
        data = self.data()
        for sql in ("DROP TABLE sales", "SELECT 1; DROP TABLE sales", "COPY sales TO '/tmp/gm-out.csv'", "SELECT * FROM read_csv('/etc/hosts')", "SET memory_limit = '9GB'"):
            with self.assertRaises(ValueError, msg=sql):  # three refusals end the question
                app.ask(data, "q", scripted(*[("run_sql", {"sql": sql})] * 3))
        self.assertEqual(data.con.execute("SELECT count(*) FROM sales").fetchone()[0], 3)

    def test_words_without_a_query_have_no_source(self):
        self.assertIn("no source", app.ask(self.data(), "q", scripted("I can only read."))["said_only"])

    def test_database_files(self):
        path = os.path.join(self.dir.name, "shop.duckdb")
        con = duckdb.connect(path)
        con.execute("CREATE TABLE sales AS SELECT 'Prague' AS shop, DATE '2026-01-01' AS day, 5 AS amount")
        con.close()
        data = self.data(database="shop.duckdb")
        self.assertEqual(agent.schema_text(data.con), "sales(shop VARCHAR, day DATE, amount INTEGER)")
        self.assertEqual(app.ask(data, "q", scripted(("query_metric", {"metric": "revenue"}), "x"))["show"]["tiles"][0]["value"], "$5.00")

    def test_a_password_in_the_address_is_refused_and_never_repeated(self):
        for target in ("postgresql://me:secret@host/db", "nowhere.duckdb"):
            with self.assertRaises(ValueError) as e:
                self.data(database=target)
            self.assertNotIn("secret", str(e.exception))


class Prompt(unittest.TestCase):
    def test_files_and_openmetadata_give_the_model_the_same_text(self):
        """The eval was measured on the OpenMetadata route. This plays OpenMetadata's answers back from the files."""
        import html
        terms = [{"name": t["name"], "displayName": t["displayName"], "description": html.escape(t["description"])} for t in openmetadata_glossary.parse_glossary_md()]
        shelf = []
        for m in metrics.load_yaml()["metrics"]:
            dims = [{"name": k, "expression": v} for k, v in (m.get("dimensions") or {}).items()] + ([{"name": "time", "expression": m["time"]}] if m.get("time") else [])
            shelf.append({"name": m["name"], "description": html.escape(m["description"]), "metricExpression": {"code": html.escape(m["sql"])}, "dimensions": dims, "domains": [{"name": m["domain"]}]})

        def server(method, path, *a):
            return {"data": terms[::-1] if "glossaryTerms" in path else shelf[::-1]}
        with mock.patch.object(openmetadata_glossary, "_request", server), mock.patch.object(openmetadata_glossary, "token", lambda: ""), \
                mock.patch.object(metrics, "_request", server), mock.patch.object(metrics, "token", lambda: ""):
            live, glossary = metrics.load("openmetadata"), openmetadata_glossary.glossary_text()
        files = metrics.load("files")
        self.assertEqual(metrics.catalog_text(live), metrics.catalog_text(files))
        self.assertEqual(agent.query_metric_tool(live), agent.query_metric_tool(files))
        self.assertEqual(glossary, openmetadata_glossary.prompt_text(openmetadata_glossary.parse_glossary_md()))


class Providers(unittest.TestCase):
    def test_openai_and_gemini_run_the_same_loop(self):
        """A pretend provider: the key goes to the right address, the tool result comes back, the answer is read."""
        sent = []
        replies = {"openai": [{"status": "completed", "output": [{"type": "function_call", "call_id": "c", "name": "run_sql", "arguments": '{"sql": "SELECT 41 + 1 AS n"}'}]},
                              {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "42"}]}]}],
                   "gemini": [{"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "c", "function": {"name": "run_sql", "arguments": '{"sql": "SELECT 41 + 1 AS n"}'}}]}}]},
                              {"choices": [{"message": {"role": "assistant", "content": "42"}}]}]}
        for ai, answers in replies.items():
            left = list(answers)
            with mock.patch.object(llm, "_post", lambda p, key, path, body: sent.append((p, key, body)) or left.pop(0)), \
                    mock.patch.multiple(agent, PROVIDER=ai, MODEL=agent.MODELS[ai], GLOSSARY="", METRICS=False):
                self.assertEqual(agent.ask("q", llm.client(ai, "k-123"), duckdb.connect()), ("SELECT 41 + 1 AS n", "42"))
            self.assertIn("42", json.dumps(sent[-1][2]))

    def test_an_error_never_holds_the_key(self):
        self.assertNotIn("k-secret", llm.reason("openai", 400, {"error": {"message": "bad k-secret here"}}, "k-secret"))
        self.assertIn("refused this key", llm.reason("gemini", 400, [{"error": {"message": "API key not valid"}}], "k-secret"))


class Server(Base):
    def setUp(self):
        super().setUp()
        app.Handler.data = self.data()
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, body=None, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", body and json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(r) as a:
                return a.status, a.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_pages(self):
        with mock.patch.object(app, "claude_signed_in", lambda: True):
            self.assertIn("Connect your AI", self.get("/")[1])
            app.save_settings({"ai": "claude-code"})
            self.assertIn("Ask your data", self.get("/")[1])
            self.assertIn("my shop", self.get("/")[1])
        for path in ("/app.js", "/app.css", "/mayor.svg"):
            self.assertEqual(self.get(path)[0], 200)
        self.assertEqual(self.get("/../app.py")[0], 404)

    def test_only_this_page_may_ask(self):
        self.assertEqual(self.get("/", Host="evil.example")[0], 403)
        self.assertEqual(self.get("/api/ask", {"question": "q"}, **{"Content-Type": "text/plain"})[0], 403)
        code, body = self.get("/api/ask", {"question": "q"}, **{"Content-Type": "application/json"})
        self.assertEqual((code, "No AI is connected" in body), (400, True))


if __name__ == "__main__":
    unittest.main()
