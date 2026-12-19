"""Re-score saved results with the current scorer, re-running each saved SQL. No API calls.

Questions like "last 30 days" move with the calendar, so each file is scored with the clock set to when it was saved.
"""
import collections, datetime as dt, glob, json, sys
from zoneinfo import ZoneInfo

import yaml
import agent, eval as ev

con = agent.connect()


def set_clock(when):
    """current_date and friends answer `when` on this connection. The database and the agent are untouched."""
    at = f"TIMESTAMPTZ '{when.astimezone(dt.timezone.utc).isoformat()}'"
    for name in ("now", "current_timestamp", "get_current_timestamp"):
        con.execute(f"CREATE OR REPLACE TEMP MACRO {name}() AS {at}")
    for name in ("current_date", "today"):
        con.execute(f"CREATE OR REPLACE TEMP MACRO {name}() AS CAST({at} AS DATE)")


qs = {q["id"]: q for q in yaml.safe_load(open("evals/questions.yaml"))}
groups = collections.defaultdict(list)
for f in sorted(glob.glob("results/*.json")):
    d = json.load(open(f))
    set_clock(dt.datetime.strptime("-".join(f[:-5].rsplit("-", 2)[1:]), "%Y%m%d-%H%M%S").replace(tzinfo=ZoneInfo("Europe/Prague")))  # the runs were saved in Prague time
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
