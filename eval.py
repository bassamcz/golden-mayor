"""Score agent.py on evals/questions.yaml by execution accuracy.

For each question: ask the agent, run its final SQL and the gold SQL on the same
database, and compare the results.
- Column names never matter. Extra agent columns are fine if every gold column is there.
- Row order matters only when the question has `ordered: true` (rankings).
- Numbers match within 0.05 absolute (gold is often rounded to 1-2 decimals).

Usage: PROVIDER=deepseek python eval.py   (writes results/<provider>-<model>-<time>.json)
"""
import datetime as dt
import itertools
import json
import math
import os

import yaml

import agent

HERE = os.path.dirname(__file__)


def same_value(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return math.isclose(a, b, rel_tol=0, abs_tol=0.0501)  # 0.05 plus float noise: 11.65 vs gold 11.6
    if isinstance(a, (dt.date, dt.datetime)) and isinstance(b, (dt.date, dt.datetime)):
        return str(a)[:10] == str(b)[:10]
    return str(a).strip().lower() == str(b).strip().lower()


def same_rows(gold_rows, agent_rows, ordered):
    if len(gold_rows) != len(agent_rows):
        return False
    if not ordered:
        key = lambda r: tuple(str(v) for v in r)
        gold_rows, agent_rows = sorted(gold_rows, key=key), sorted(agent_rows, key=key)
    return all(all(same_value(g, a) for g, a in zip(gr, ar)) for gr, ar in zip(gold_rows, agent_rows))


def matches(gold_rows, agent_rows, ordered):
    """True if some choice of agent columns reproduces the gold result."""
    if not gold_rows or not agent_rows:
        return gold_rows == agent_rows
    n_gold, n_agent = len(gold_rows[0]), len(agent_rows[0])
    if n_agent < n_gold:
        return False
    for cols in itertools.permutations(range(n_agent), n_gold):
        projected = [tuple(r[c] for c in cols) for r in agent_rows]
        if same_rows(gold_rows, projected, ordered):
            return True
    return False


def accepted(q, gold, got, con):
    """Matches the gold answer, or the second reading for the few questions with two valid readings."""
    alts = [gold] + ([con.execute(q["also_accept_sql"]).fetchall()] if "also_accept_sql" in q else [])
    return any(matches(g, got, q.get("ordered", False)) for g in alts)


def run_question(q, client, con):
    sql, answer = agent.ask(q["question"], client=client, con=con)
    gold = con.execute(q["gold_sql"]).fetchall()
    if sql is None:
        return {"id": q["id"], "correct": False, "sql": None, "answer": answer, "why": "no SQL ran"}
    try:
        got = con.execute(sql).fetchall()
    except Exception as e:
        return {"id": q["id"], "correct": False, "sql": sql, "answer": answer, "why": f"agent SQL failed: {e}"}
    ok = accepted(q, gold, got, con)
    return {"id": q["id"], "correct": ok, "sql": sql, "answer": answer,
            "why": "" if ok else f"gold {gold[:3]} vs agent {got[:3]}"}


def main():
    questions = yaml.safe_load(open(os.path.join(HERE, "evals", "questions.yaml")))
    client, con = agent.make_client(), agent.connect()
    results = []
    for q in questions:
        r = run_question(q, client, con)
        r["level"] = q["level"]
        results.append(r)
        print(f"{r['id']} {q['level']:6} {'PASS' if r['correct'] else 'FAIL'} {r['why'][:120]}", flush=True)

    score = sum(r["correct"] for r in results)
    print(f"\n{agent.PROVIDER}/{agent.MODEL}{(' +' + ('glossary' if agent.GLOSSARY == '1' else agent.GLOSSARY)) if agent.GLOSSARY else ''}{' +metrics' if agent.METRICS else ''}: {score}/{len(results)}")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(HERE, "results", f"{agent.PROVIDER}-{agent.MODEL}{'-glossary' if agent.GLOSSARY == '1' else ('-' + agent.GLOSSARY if agent.GLOSSARY else '')}{'-metrics' if agent.METRICS else ''}-{stamp}.json")
    json.dump({"provider": agent.PROVIDER, "model": agent.MODEL, "glossary": agent.GLOSSARY, "metrics": agent.METRICS, "score": score, "total": len(results),
               "results": results}, open(path, "w"), indent=2, default=str)
    print(f"saved {path}")


if __name__ == "__main__":
    main()
