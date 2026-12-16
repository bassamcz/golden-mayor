"""Second answer key: another vendor writes SQL for every question from the written definitions only.

It never sees gold_sql. Its results are compared with the gold answers, and every disagreement goes to a human.
Usage: PROVIDER=deepseek MODEL=deepseek-v4-pro python crosscheck.py   (or PROVIDER=agy)
"""
import json, os, re, time
import yaml
import agent, eval as ev

PROMPT = """You are writing the answer key for a test of business questions on a DuckDB database (UTC).
Write one SQL query that answers the question exactly as the definition says. Use the glossary for every term.
Relative dates are relative to now (CURRENT_DATE / now()).

Schema:
{schema}

Glossary:
{glossary}

Question: {question}
Definition: {definition}
{extra}
Reply with the SQL only."""


def ask_model(client, prompt):
    if agent.PROVIDER == "agy":
        out, _ = agent.agy_call(prompt, {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]})
        return out["sql"]
    r = client.messages.create(model=agent.MODEL, max_tokens=8000, messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in r.content if b.type == "text")
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


def main():
    con, client = agent.connect(), agent.make_client()
    qs = yaml.safe_load(open("evals/questions.yaml"))
    base = dict(schema=agent.schema_text(con), glossary=open(agent.GLOSSARY_FILE).read())
    rows, agree = [], 0
    for q in qs:
        extra, sql, got = "", "", None
        for _ in range(2):  # one retry with the error message
            sql = ask_model(client, PROMPT.format(question=q["question"], definition=q["definition"], extra=extra, **base))
            try:
                got = con.execute(sql).fetchall()
                break
            except Exception as e:
                extra = f"Your previous query failed: {str(e)[:300]}\nPrevious query: {sql}"
        gold = con.execute(q["gold_sql"]).fetchall()
        ok = got is not None and ev.matches(gold, got, q.get("ordered", False))
        agree += ok
        rows.append({"id": q["id"], "agree": ok, "sql": sql, "gold": str(gold[:5]), "got": str((got or [])[:5])})
        print(q["id"], "agree" if ok else f"DIFFERS gold {gold[:3]} vs {(got or [])[:3]}", flush=True)
    os.makedirs("evals/crosscheck", exist_ok=True)
    path = f"evals/crosscheck/{agent.PROVIDER}-{agent.MODEL}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    json.dump({"model": agent.MODEL, "agree": agree, "rows": rows}, open(path, "w"), indent=2)
    print(f"{agree}/{len(qs)} agree -> {path}")


if __name__ == "__main__":
    main()
