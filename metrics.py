"""Certified metrics: metrics.yaml -> OpenMetadata -> the agent's query_metric tool.

python metrics.py seed    creates the domains and metrics in OpenMetadata from metrics.yaml
python metrics.py check   offline self-check: reference calls reproduce the gold answer of every covered question

The agent picks a metric, dimensions, filters and a period; build_sql fills the stored template.
Same choice, same SQL, same number: the determinism comes from here, not from the model.
"""
import os
import sys
import urllib.error

import yaml

from openmetadata_glossary import _request, token

HERE = os.path.dirname(__file__)

PERIODS = {
    "all_time": None,
    "last_month": "{t} >= DATE_TRUNC('month', CURRENT_DATE) - INTERVAL 1 MONTH AND {t} < DATE_TRUNC('month', CURRENT_DATE)",
    "month_before_last": "{t} >= DATE_TRUNC('month', CURRENT_DATE) - INTERVAL 2 MONTH "
                         "AND {t} < DATE_TRUNC('month', CURRENT_DATE) - INTERVAL 1 MONTH",
    # data has future-dated rows; "last 30 days" stops at now
    "last_30_days": "{t} >= CURRENT_DATE - INTERVAL 30 DAY AND {t} <= CURRENT_TIMESTAMP",
}
# ties broken by the dimensions, so the same call always returns rows in the same order
ORDERS = {"none": "ORDER BY {dims}", "value_desc": "ORDER BY value DESC, {dims}", "value_asc": "ORDER BY value ASC, {dims}",
          "dimension": "ORDER BY {dims}"}


def load_yaml(folder=HERE):
    return yaml.safe_load(open(os.path.join(folder, "metrics.yaml")))


def load(source, folder=HERE):
    """The certified metrics, from OpenMetadata or straight from metrics.yaml. Same order, so the model reads the same prompt."""
    return load_from_openmetadata() if source == "openmetadata" else sorted(load_yaml(folder)["metrics"], key=lambda m: m["name"])


def dimensions_of(m):
    dims = dict(m.get("dimensions") or {})
    if m.get("time"):
        dims["month"] = f"DATE_TRUNC('month', {m['time']})"
        dims["year"] = f"EXTRACT(year FROM {m['time']})"
    return dims


def quote(v):
    return "'" + str(v).replace("'", "''") + "'"  # SQL string literal; connection is read-only anyway


def build_sql(m, group_by=(), filters=(), period="all_time", order="none", limit=None,
              compare_period=None, compare_filters=(), change="percent"):
    """Raises ValueError for anything not in the metric's definition.

    With compare_period or compare_filters, returns the change from a base (same metric, same group_by,
    filters overridden by compare_filters, period by compare_period) to the current: value = change,
    plus current and base. The arithmetic happens in SQL, not in the model."""
    if order not in ORDERS:
        raise ValueError(f"unknown order {order!r}; use one of {', '.join(ORDERS)}")
    current = _select(m, group_by, filters, period)
    if compare_period is None and not compare_filters:
        sql = current
        value_order = ORDERS[order]
    else:
        if change not in ("percent", "absolute"):
            raise ValueError("change must be percent or absolute")
        overridden = {f["dimension"] for f in compare_filters}
        base = _select(m, group_by, [f for f in filters if f["dimension"] not in overridden] + list(compare_filters),
                       compare_period or period)
        calc = ("ROUND(100.0 * (c.value - b.value) / b.value, 1)" if change == "percent"
                else "ROUND(c.value - b.value, 2)")
        join = f"JOIN b USING ({', '.join(group_by)})" if group_by else "CROSS JOIN b"
        sql = (f"WITH c AS (\n{current}\n), b AS (\n{base}\n)\n"
               f"SELECT {''.join(f'c.{d}, ' for d in group_by)}{calc} AS value, c.value AS current, b.value AS base\n"
               f"FROM c {join}")
        value_order = ORDERS[order]
    if group_by:
        sql += "\n" + value_order.format(dims=", ".join(str(i + 1) for i in range(len(group_by))))
    if limit:
        sql += f"\nLIMIT {int(limit)}"
    return sql


def _select(m, group_by, filters, period):
    dims = dimensions_of(m)
    for d in list(group_by) + [f["dimension"] for f in filters]:
        if d not in dims:
            raise ValueError(f"metric {m['name']} has no dimension {d!r}; it has: {', '.join(dims) or 'none'}")
    if period not in PERIODS:
        raise ValueError(f"unknown period {period!r}; use one of {', '.join(PERIODS)}")
    if PERIODS[period] and not m.get("time"):
        raise ValueError(f"metric {m['name']} has no date, so only period all_time works")

    def target(d):  # month filters take 'YYYY-MM', e.g. '2026-11'
        return f"strftime({m['time']}, '%Y-%m')" if d == "month" else f"CAST({dims[d]} AS VARCHAR)"
    where = [f"{target(f['dimension'])} IN ({', '.join(quote(v) for v in f['values'])})" for f in filters]
    if PERIODS[period]:
        where.append(PERIODS[period].format(t=m["time"]))
    select_dims = "".join(f"{dims[d]} AS {d}, " for d in group_by)
    group = f"GROUP BY {', '.join(str(i + 1) for i in range(len(group_by)))}" if group_by else ""
    return (m["sql"].replace("{dimensions}", select_dims)
                    .replace("{filters}", "".join(f"AND {w} " for w in where))
                    .replace("{group_by}", group)).strip()


# ---- OpenMetadata ----

def seed():
    t, spec = token(), load_yaml()
    for name, desc in spec["domains"].items():
        try:
            _request("POST", "/api/v1/domains", t, {"name": name, "description": desc, "domainType": "Aggregate"})
            print("domain", name)
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise RuntimeError(f"domain {name}: {e.code} {e.read().decode()[:300]}")
    for m in spec["metrics"]:
        dims = [{"name": k, "type": "CATEGORICAL", "expression": v} for k, v in (m.get("dimensions") or {}).items()]
        if m.get("time"):
            dims.append({"name": "time", "type": "TIME", "expression": m["time"]})
        body = {"name": m["name"], "description": m["description"],
                "metricExpression": {"language": "SQL", "code": m["sql"]},
                "metricType": m["type"], "unitOfMeasurement": m["unit"],
                "dimensions": dims, "domains": [m["domain"]]}
        if m.get("custom_unit"):
            body["customUnitOfMeasurement"] = m["custom_unit"]
        try:
            _request("POST", "/api/v1/metrics", t, body)
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise RuntimeError(f"metric {m['name']}: {e.code} {e.read().decode()[:300]}")
            _request("PUT", "/api/v1/metrics", t, body)  # update on re-seed
        print("metric", m["name"])


def load_from_openmetadata():
    """Same shape as metrics.yaml entries, read live from OpenMetadata."""
    import html
    data = _request("GET", "/api/v1/metrics?limit=1000&fields=domains", token())["data"]
    out = []
    for d in data:
        dims = {x["name"]: x["expression"] for x in d.get("dimensions") or []}
        time = dims.pop("time", None)
        out.append({"name": d["name"], "description": html.unescape(d.get("description", "")),
                    "domain": (d.get("domains") or [{}])[0].get("name", ""),
                    "sql": html.unescape(d["metricExpression"]["code"]), "time": time,
                    "unit": d.get("unitOfMeasurement"), "custom_unit": d.get("customUnitOfMeasurement"),
                    "dimensions": {k: html.unescape(v) for k, v in dims.items()}})
    return sorted(out, key=lambda m: m["name"])


def catalog_text(metrics):
    lines = []
    for m in metrics:
        lines.append(f"- {m['name']} ({m['domain']}): {m['description']} "
                     f"Dimensions: {', '.join(dimensions_of(m)) or 'none'}.")
    return "\n".join(lines)


# ---- offline self-check ----

REFERENCE = {  # question id -> the query_metric call a correct agent would make
    "q01": ("customers", {}), "q02": ("orders", {"filters": [{"dimension": "status", "values": ["Cancelled"]}]}),
    "q03": ("customers", {"group_by": ["country"], "order": "value_desc", "limit": 1}),
    "q04": ("average_customer_age", {}),
    "q05": ("revenue", {"group_by": ["brand"], "order": "value_desc", "limit": 5}),
    "q06": ("orders", {"group_by": ["traffic_source"], "order": "value_desc", "limit": 1}),
    "q07": ("return_rate", {"group_by": ["category"], "order": "dimension"}),
    "q08": ("orders", {"group_by": ["month"], "filters": [{"dimension": "year", "values": ["2025"]}], "order": "dimension"}),
    "q09": ("revenue", {"period": "last_month"}), "q10": ("repeat_customer_rate", {}),
    "q13": ("customers", {"group_by": ["gender"]}),
    "q15": ("orders", {"filters": [{"dimension": "status", "values": ["Processing"]}]}),
    "q18": ("customers", {"filters": [{"dimension": "year", "values": ["2025"]}]}),
    "q20": ("orders", {"filters": [{"dimension": "status", "values": ["Returned"]}]}),
    "q22": ("customers", {"filters": [{"dimension": "country", "values": ["Germany"]}]}),
    "q23": ("revenue", {"group_by": ["department"]}),
    "q24": ("items_sold", {"group_by": ["category"], "order": "value_desc", "limit": 3}),
    "q25": ("items_shipped", {"group_by": ["distribution_center"]}),
    "q27": ("revenue", {"group_by": ["country"], "order": "value_desc", "limit": 1}),
    "q28": ("orders", {"group_by": ["traffic_source"], "filters": [{"dimension": "year", "values": ["2025"]}]}),
    "q31": ("items_sold", {"group_by": ["brand"], "order": "value_desc", "limit": 5}),
    "q32": ("revenue", {"group_by": ["year"], "filters": [{"dimension": "year", "values": ["2023", "2024", "2025"]}]}),
    "q33": ("sessions", {"filters": [{"dimension": "month", "values": ["2026-11"]}]}),
    "q34": ("customers", {"group_by": ["state"], "filters": [{"dimension": "country", "values": ["United States"]}],
                          "order": "value_desc", "limit": 1}),
    "q35": ("avg_delivery_days", {}), "q36": ("cancellation_rate", {}), "q37": ("average_order_value", {}),
    "q38": ("revenue", {"period": "last_30_days"}),
    "q39": ("revenue", {"period": "last_month", "compare_period": "month_before_last"}),
    "q44": ("revenue", {"group_by": ["category"], "filters": [{"dimension": "year", "values": ["2025"]}],
                        "compare_filters": [{"dimension": "year", "values": ["2024"]}], "change": "absolute",
                        "order": "value_desc", "limit": 1}), "q40": ("gross_margin", {"group_by": ["department"]}),
    "q41": ("conversion_rate", {}), "q42": ("active_customers", {"period": "last_month"}),
    "q43": ("repeat_revenue_share", {}),
    "q45": ("new_customers", {"filters": [{"dimension": "year", "values": ["2025"]}]}),
    "q47": ("revenue", {"group_by": ["traffic_source"], "order": "value_desc", "limit": 3}),
    "q48": ("return_rate", {"group_by": ["department"]}),
    "q50": ("revenue", {"group_by": ["distribution_center"], "period": "last_month"}),
}


def check(metrics):
    import agent
    import eval as ev
    con = agent.connect()
    by_name = {m["name"]: m for m in metrics}
    questions = {q["id"]: q for q in yaml.safe_load(open(os.path.join(HERE, "evals", "questions.yaml")))}
    covered = {q for m in load_yaml()["metrics"] for q in m["covers"]}
    assert covered == set(REFERENCE), f"covers vs REFERENCE differ: {covered ^ set(REFERENCE)}"
    bad = 0
    for qid, (name, kw) in sorted(REFERENCE.items()):
        q = questions[qid]
        got = con.execute(build_sql(by_name[name], **kw)).fetchall()
        gold = con.execute(q["gold_sql"]).fetchall()
        if not ev.matches(gold, got, q.get("ordered", False)):
            bad += 1
            print("MISMATCH", qid, name, gold[:3], got[:3])
    try:  # the guard rails must refuse what is not defined
        build_sql(by_name["revenue"], group_by=["colour"])
        raise AssertionError("unknown dimension accepted")
    except ValueError:
        pass
    print(f"{len(REFERENCE) - bad}/{len(REFERENCE)} covered questions reproduced; "
          f"{len(questions) - len(REFERENCE)} held out")
    return bad == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["seed"]:
        seed()
    elif sys.argv[1:] == ["check"]:
        sys.exit(0 if check(load_yaml()["metrics"]) else 1)
    elif sys.argv[1:] == ["check-openmetadata"]:
        sys.exit(0 if check(load_from_openmetadata()) else 1)
    else:
        print(catalog_text(load_from_openmetadata()))
