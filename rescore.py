"""Re-score saved results with the current scorer, re-running each saved SQL. No API calls."""
import collections, glob, json, sys
import yaml
import agent, eval as ev

con = agent.connect()
qs = {q["id"]: q for q in yaml.safe_load(open("evals/questions.yaml"))}
groups = collections.defaultdict(list)
for f in sorted(glob.glob("results/*.json")):
    d = json.load(open(f))
    score = 0
    for r in d["results"]:
        q = qs[r["id"]]
        gold = con.execute(q["gold_sql"]).fetchall()
        try:
            got = con.execute(r["sql"]).fetchall() if r["sql"] else None
        except Exception:
            got = None
        r["correct"] = got is not None and ev.accepted(q, gold, got, con)
        score += r["correct"]
    d["score"] = score
    json.dump(d, open(f, "w"), indent=2, default=str)
    groups[f.split("/")[-1].rsplit("-", 2)[0]].append(score)
for k, v in groups.items():
    print(f"{k:40} {v} mean {sum(v)/len(v):.1f}")
