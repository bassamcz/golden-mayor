"""Rows in, chart out. Code picks the form and draws it; no AI is asked, so no AI can type a number into a chart.

pick(cols, rows)   decides what the rows are: one number, a line over time, bars, or only a table
svg(panel, width)  draws one panel of that as SVG

Rules that keep a chart honest: one axis per chart, bars start at zero, a missing value is a gap and never a zero,
and the part of a long list that does not fit is named, never added up into "Other" (a sum of averages or rates is wrong).
"""
import datetime as dt
import json
import math
import re
from decimal import Decimal
from html import escape

SERIES = ("#d28e05", "#338ced", "#e24d8b")  # checked together for colour blindness on SURFACE
BLUE = SERIES[1]  # also the bars below zero
SURFACE, INK, MUTED, GRID = "#112136", "#f4f1e8", "#a9b3c6", "#2a3b57"
FONT = 'font-family="system-ui,-apple-system,Segoe UI,sans-serif"'
MAX_BARS, MAX_PANELS, MAX_SMALL = 15, 3, 6
TIME_PART = re.compile(r"(order_|created_|signup_|sale_)?(year|quarter|month|week|day|hour|weekday|dow)(_?(number|num|of_\w+))?", re.I)
NO_VALUE = "(no value)"


# ---------- what is in the rows ----------

def number(v):
    """The value as a float, or None when there is nothing to draw."""
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        return None
    return float(v) if math.isfinite(v) else None


def moment(v):
    """A date, when the value is one or is written like one (2026-11 or 2026-11-30)."""
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day)
    if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", v):
        try:
            return dt.datetime.strptime(v, "%Y-%m-%d" if len(v) > 7 else "%Y-%m")
        except ValueError:
            return None
    return None


def kinds(cols, rows):
    """'time', 'measure', 'label', 'id' or 'empty' for each column."""
    out = []
    for i, name in enumerate(cols):
        seen = [r[i] for r in rows if r[i] is not None]
        whole = seen and all(isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) and float(v).is_integer() for v in seen if number(v) is not None)
        numeric = seen and all(isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) for v in seen)
        part = TIME_PART.fullmatch(name)
        if not seen:
            out.append("empty")
        elif all(moment(v) for v in seen):
            out.append("time")
        elif numeric and whole and part and part[2].lower() == "year" and all(1900 <= v <= 2100 for v in seen):
            out.append("time")
        elif numeric and whole and re.search(r"(^|_)id$", name, re.I):
            out.append("id")
        elif numeric and not (whole and part):
            out.append("measure")
        else:
            out.append("label")
    if len(rows) > 1 and "time" not in out and "label" not in out and out.count("measure") > 1:
        i = out.index("measure")  # two number columns and nothing to name the rows: the first one does, when it can (age, orders)
        first = [r[i] for r in rows]
        if len(set(first)) == len(first) and all(number(v) is not None and float(v).is_integer() for v in first):
            out[i] = "label"
    return out


def text(v):
    if v is None or v == "":
        return NO_VALUE
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d" if (v.hour, v.minute, v.second) == (0, 0, 0) else "%Y-%m-%d %H:%M")
    if isinstance(v, (float, Decimal)):
        return f"{v:,.6f}".rstrip("0").rstrip(".") if number(v) is not None else NO_VALUE
    return str(v)


def fmt(v, unit="", short=False):
    """A number the way people write it: $1,234.50, 11.7%, 4 days. short is for the tips of bars and the axis."""
    if v is None:
        return NO_VALUE
    v, end = float(v), ""
    if short:
        for size, mark in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(v) >= size * (10 if mark == "K" else 1):
                v, end = v / size, mark
                break
    digits = 0 if v.is_integer() and unit != "$" or short and abs(v) >= 100 else 1 if short else 2
    s = f"{abs(v):,.{digits}f}"
    if "." in s and unit != "$" or short and s.endswith(".0"):
        s = s.rstrip("0").rstrip(".")
    if s.strip("0.,") == "" and v:  # a small number must not look like zero
        s = f"{abs(v):.2g}"
    sign = "-" if v < 0 and s.strip("0.,") else ""
    return sign + ("$" if unit == "$" else "") + s + end + ("%" if unit == "%" else f" {unit}" if unit not in ("", "$") else "")


# ---------- which form fits ----------

def pick(cols, rows, unit="", title="", only=None, today=None):
    """What to show: {"kind": "none" | "number" | "chart" | "table", "title", "note", ...}.

    unit: "$", "%", a word such as "days", or "" when nobody declared one. only: the one column to draw, when the rest is background."""
    show = {"kind": "table", "title": title, "note": "", "panels": []}
    if not rows:
        return show | {"kind": "none", "note": "The query ran, but nothing matched."}
    kind = kinds(cols, rows)
    measures = [i for i, k in enumerate(kind) if k == "measure" and (only is None or cols[i] == only)]
    time = [i for i, k in enumerate(kind) if k == "time"]
    labels = [i for i, k in enumerate(kind) if k == "label"] or [i for i, k in enumerate(kind) if k == "id"]
    if len(rows) == 1:
        return show | one_row(cols, rows[0], kind, unit, measures)
    if not measures or all(number(r[i]) is None for r in rows for i in measures):
        return show | {"note": "There are no numbers to draw here."}

    month = next((i for i in labels if TIME_PART.fullmatch(cols[i]) and TIME_PART.fullmatch(cols[i])[2].lower() == "month"), None)
    if len(time) == 1 and month is not None and all(isinstance(r[time[0]], int) and number(r[month]) in range(1, 13) for r in rows):
        rows = [(*r[:time[0]], dt.date(int(r[time[0]]), int(r[month]), 1), *r[time[0] + 1:]) for r in rows]  # year and month in two columns
        labels.remove(month)
    if len(time) == 1 and len(labels) <= 1 and len({r[time[0]] for r in rows}) > 1:
        return show | over_time(cols, rows, time[0], labels, measures, unit, today)
    labels = sorted(time + labels)
    if not labels:
        return show
    if len(labels) == 1 and all(number(r[labels[0]]) is not None for r in rows) and len(rows) > MAX_BARS and len({r[labels[0]] for r in rows}) == len(rows):
        return show | over_time(cols, rows, labels[0], [], measures, unit, today)  # a long run of numbers, such as ages
    return show | bars(cols, rows, labels, measures, unit)


def one_row(cols, row, kind, unit, measures):
    name = " · ".join(text(row[i]) for i, k in enumerate(kind) if k in ("label", "time"))
    tiles = [{"label": pretty(cols[i]), "value": fmt(number(row[i]), unit)} for i in measures]
    if not tiles and name:
        return {"kind": "number", "tiles": [{"label": "", "value": name}]}
    if not tiles:  # only an id, or nothing at all
        i = next((i for i, k in enumerate(kind) if k == "id"), None)
        return {"kind": "none", "note": "The query ran, but the answer is empty."} if i is None else {"kind": "number", "tiles": [{"label": pretty(cols[i]), "value": text(row[i])}]}
    if len(tiles) == 1:
        tiles[0]["label"] = name
    return {"kind": "number", "tiles": tiles[:4], "name": name if len(tiles) > 1 else ""}


def pretty(name):
    return re.sub(r"[_\s]+", " ", str(name)).strip().capitalize()


def over_time(cols, rows, x, labels, measures, unit, today):
    """Lines. Up to three groups share a chart, up to six get a small chart each on the same scale."""
    point = (lambda v: moment(v) or (dt.datetime(int(v), 1, 1) if cols[x].lower().endswith("year") else None)) if moment(rows[0][x]) or cols[x].lower().endswith("year") else number
    dated = [r for r in rows if r[x] is not None and point(r[x]) is not None]
    gone = "Rows without a date are only in the table." if len(dated) < len(rows) else ""
    rows = dated
    dates = sorted({point(r[x]) for r in rows})
    if len(dates) < 2:
        return {"note": gone}
    label = labels[0] if labels else None
    groups = list(dict.fromkeys(text(r[label]) for r in rows)) if labels else [""]
    if len({(point(r[x]), text(r[label]) if labels else "") for r in rows}) < len(rows):
        return {"note": "Several rows share the same date, so a line would hide some of them."}
    notes = []

    def line(i, g):
        at = {point(r[x]): number(r[i]) for r in rows if not labels or text(r[label]) == g}
        return {"name": g, "values": [at.get(d) for d in dates]}

    if labels:
        lines = [line(measures[0], g) for g in groups]
        if len(measures) > 1:
            notes.append(f"Shown: {pretty(cols[measures[0]])}. The other columns are in the table.")
        if len(lines) > MAX_SMALL:
            lines = sorted(lines, key=lambda s: -max((abs(v) for v in s["values"] if v is not None), default=0))[:MAX_SMALL]
            notes.append(f"{MAX_SMALL} of {len(groups)} shown, the ones that reach highest. The rest are in the table.")
        every = [v for s in lines for v in s["values"] if v is not None]
        panels = [{"title": "", "series": lines}] if len(lines) <= len(SERIES) else [{"title": s["name"], "series": [s], "range": (min(every), max(every))} for s in lines]
    else:
        panels = [{"title": pretty(cols[i]) if len(measures) > 1 else "", "series": [line(i, "")]} for i in measures[:MAX_PANELS]]
        if len(measures) > MAX_PANELS:
            notes.append("The other columns are in the table.")
    step = step_of(dates)
    today = today or dt.datetime.now()
    if step in ("month", "year") and (dates[-1].year, dates[-1].month if step == "month" else 0) == (today.year, today.month if step == "month" else 0):
        notes.append(f"{when(dates[-1], step)} is not over yet.")
    return {"kind": "chart", "note": " ".join([gone, *notes]).strip(), "panels": [p | {"form": "line", "x": dates, "step": step, "unit": unit} for p in panels]}


def step_of(dates):
    if not isinstance(dates[0], dt.datetime):
        return "number"
    if any((d.hour, d.minute, d.second) != (0, 0, 0) for d in dates):
        return "time"
    if all(d.day == 1 for d in dates):
        return "year" if all(d.month == 1 for d in dates) else "month"
    return "day"


def when(d, step):
    return text(d) if step in ("number", "time") else d.strftime({"year": "%Y", "month": "%b %Y", "day": "%d %b %Y"}[step]).lstrip("0")


def bars(cols, rows, labels, measures, unit):
    """Sideways bars, so long names stay readable. Two labels share a chart when one has at most three values, up to six get a small chart each."""
    notes = []
    names = [i for i in labels if len({text(r[i]) for r in rows}) == len(rows)]
    if len(labels) == 2 and not names:
        a, b = sorted(labels, key=lambda i: (len({text(r[i]) for r in rows}), -i))
        groups, rowsof = list(dict.fromkeys(text(r[a]) for r in rows)), list(dict.fromkeys(text(r[b]) for r in rows))
        at = {(text(r[b]), text(r[a])): number(r[measures[0]]) for r in rows}
        if len(at) == len(rows) and len(groups) <= MAX_SMALL and len(rowsof) <= MAX_BARS:
            if len(measures) > 1:
                notes.append(f"Shown: {pretty(cols[measures[0]])}. The other columns are in the table.")
            series = [{"name": g, "values": [at.get((n, g)) for n in rowsof]} for g in groups]
            every = [v for v in at.values() if v is not None]
            panels = [{"title": "", "series": series}] if len(series) <= len(SERIES) else [{"title": s["name"], "series": [s], "range": (min(every), max(every))} for s in series]
            return {"kind": "chart", "note": " ".join(notes), "panels": [p | {"form": "bars", "unit": unit, "names": rowsof} for p in panels]}
    show = names[:1] or labels
    if len(show) > 2:
        return {"note": "Too many columns name each row to draw this clearly."}
    ordered = lambda i: all(number(r[i]) is not None or re.match(r"[<>]?\s*\d", text(r[i])) for r in rows)
    first = [number(r[measures[0]]) for r in rows]
    known = [v for v in first if v is not None]
    if not ordered(show[0]) and known != sorted(known) and known != sorted(known, reverse=True):
        rows = sorted(rows, key=lambda r: -(number(r[measures[0]]) if number(r[measures[0]]) is not None else -math.inf))
    top = rows[:MAX_BARS]
    if len(rows) > MAX_BARS and known and min(known) < 0 < max(known):  # cutting the end off would hide every loss
        biggest = sorted(range(len(rows)), key=lambda k: -abs(number(rows[k][measures[0]]) or 0))[:MAX_BARS]
        top = [rows[k] for k in sorted(biggest)]
        notes.append(f"The {MAX_BARS} biggest ups and downs of {len(rows):,} rows. The rest are in the table.")
    elif len(rows) > MAX_BARS:
        notes.append(f"The first {MAX_BARS} of {len(rows):,} rows. The rest are in the table.")
    if len(measures) > MAX_PANELS:
        notes.append("The other columns are in the table.")
    return {"kind": "chart", "note": " ".join(notes), "panels": [
        {"form": "bars", "title": pretty(cols[i]) if len(measures) > 1 else "", "unit": unit, "names": [" · ".join(text(r[k]) for k in show) for r in top],
         "series": [{"name": "", "values": [number(r[i]) for r in top]}]} for i in measures[:MAX_PANELS]]}


# ---------- drawing ----------

def wide(s, size=13):
    return len(s) * size * 0.56  # close enough for a system font; names are cut to fit, values never


def cut(s, room, size=13):
    return s if wide(s, size) <= room else s[:max(1, int(room / (size * 0.56)) - 1)].rstrip() + "…"


def words(x, y, s, fill=MUTED, size=13, anchor="start", weight=400):
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" {FONT} font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" font-variant-numeric="tabular-nums">{escape(s)}</text>'


def tip(head, lines):
    """What the pointer or the keyboard shows on a mark. The page puts it in as text, never as HTML."""
    said = f"{head}: " + ", ".join(f"{n} {v}".strip() for _, n, v in lines)
    return f'class="hit" tabindex="0" role="img" aria-label="{escape(said)}" data-tip="{escape(json.dumps([head, lines]))}"'


def ticks(low, high, n=4):
    """Round numbers that cover low to high."""
    span = (high - low) or abs(high) or 1
    size = 10 ** math.floor(math.log10(span / n))
    step = next(size * m for m in (1, 2, 5, 10) if span / (size * m) <= n)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [round(i * step, 10) for i in range(first, max(last, first + 1) + 1)]


def svg(panel, width=720):
    width = max(300, min(int(width), 1200))
    parts, height = (line_marks if panel["form"] == "line" else bar_marks)(panel, width)
    many = [s["name"] for s in panel["series"]] if len(panel["series"]) > 1 else []
    top, x = [], 0
    for i, name in enumerate(many):
        name = cut(name, width / len(many) - 30)
        top += [f'<rect x="{x}" y="4" width="12" height="12" rx="3" fill="{SERIES[i]}"/>' if panel["form"] == "bars" else f'<rect x="{x}" y="9" width="14" height="3" rx="1.5" fill="{SERIES[i]}"/>', words(x + 20, 15, name, INK)]
        x += 20 + wide(name) + 22
    head = 30 if many else 0
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height + head:.0f}" width="{width}" height="{height + head:.0f}" role="group" aria-label="{escape(panel["title"] or "Chart")}">'
            + "".join(top) + f'<g transform="translate(0 {head})">' + "".join(parts) + "</g></svg>")


def bar(x0, x1, y, h, fill):
    """A bar from the zero line: square there, rounded at the end that carries the value."""
    d = 1 if x1 >= x0 else -1
    r = min(4, abs(x1 - x0), h / 2)
    return (f'<path class="mark" fill="{fill}" d="M{x0:.1f} {y:.1f}H{x1 - d * r:.1f}Q{x1:.1f} {y:.1f} {x1:.1f} {y + r:.1f}V{y + h - r:.1f}Q{x1:.1f} {y + h:.1f} {x1 - d * r:.1f} {y + h:.1f}H{x0:.1f}Z"/>')


def bar_marks(p, width):
    series, unit = p["series"], p["unit"]
    h = 20 if len(series) == 1 else 14
    row = len(series) * (h + 2) + (12 if len(series) == 1 else 16)
    known = [v for s in series for v in s["values"] if v is not None]
    low, high = min([0, *(p.get("range") or known)]), max([0, *(p.get("range") or known)])
    tips = {v: fmt(v, unit, short=True) for v in known}
    left = min(max(wide(n) for n in p["names"]), width * 0.36) + 12
    before = max((wide(tips[v]) + 8 for v in known if v < 0), default=0)
    after = max((wide(tips[v]) + 8 for v in known if v >= 0), default=0)
    room = max(width - left - before - after, 40)
    at = lambda v: left + before + (v - low) / ((high - low) or 1) * room
    out = []
    for k, name in enumerate(p["names"]):
        y = k * row + 6
        marks = []
        for j, s in enumerate(series):
            v, top = s["values"][k], y + j * (h + 2)
            if v is None:
                marks.append(words(at(0) + 6, top + h / 2 + 4.5, "no value", MUTED, 12))
                continue
            marks.append(bar(at(0), at(v), top, h, SERIES[j] if len(series) > 1 or v >= 0 else BLUE))
            marks.append(words(at(v) + (8 if v >= 0 else -8), top + h / 2 + 4.5, tips[v], INK, anchor="start" if v >= 0 else "end"))
        lines = [[SERIES[j] if len(series) > 1 or (s["values"][k] or 0) >= 0 else BLUE, s["name"], fmt(s["values"][k], unit)] for j, s in enumerate(series)]
        out.append(f'<g {tip(name, lines)}><rect x="0" y="{y - 6:.1f}" width="{width}" height="{row}" fill="transparent"/>'
                   + words(left - 12, y + (len(series) * (h + 2) - 2) / 2 + 4.5, cut(name, left - 12), INK, anchor="end") + "".join(marks) + "</g>")
    end = len(p["names"]) * row
    out.append(f'<line x1="{at(0):.1f}" x2="{at(0):.1f}" y1="0" y2="{end}" stroke="{MUTED}" stroke-width="1"/>')
    return out, end + 4


def next_step(d, step):
    if step == "year":
        return d.replace(year=d.year + 1)
    if step == "month":
        return (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return None


def line_marks(p, width):
    series, unit, xs, step = p["series"], p["unit"], p["x"], p["step"]
    known = [v for s in series for v in s["values"] if v is not None]
    low, high = p.get("range") or (min(known), max(known)) if known else (0, 1)
    if low >= 0 and low < high * 0.7 or low == high:  # start at zero, unless the whole line lives in a narrow band far from it
        low = min(0, low)
    if high <= 0:
        high = 0
    marks = ticks(low, high)
    low, high = marks[0], marks[-1]
    plot_top, plot_h = 14, 220 if not p.get("range") else 130
    axis = [fmt(t, unit, short=True) for t in marks]
    ends = [(s["name"], next((v for v in reversed(s["values"]) if v is not None), None)) for s in series]
    left = max(wide(a, 12) for a in axis) + 10
    right = max([wide(fmt(v, unit, short=True)) for _, v in ends if v is not None] + [10]) + 16
    secs = [(x - xs[0]).total_seconds() if isinstance(x, dt.datetime) else x - xs[0] for x in xs]
    room = max(width - left - right, 60)
    px = lambda i: left + 6 + secs[i] / secs[-1] * (room - 6)
    py = lambda v: plot_top + (high - v) / (high - low) * plot_h
    out = []
    for t, a in zip(marks, axis):
        out.append(f'<line x1="{left:.1f}" x2="{width - right + 6:.1f}" y1="{py(t):.1f}" y2="{py(t):.1f}" stroke="{MUTED if t == 0 else GRID}" stroke-width="1"/>' + words(left - 8, py(t) + 4, a, size=12, anchor="end"))
    last = -1e9
    for i, x in enumerate(xs):  # as many dates as fit, never one on top of another
        name = when(x, step)
        half = wide(name, 12) / 2
        c = min(max(px(i), half), width - half)
        if c - half > last + 14:
            out.append(words(c, plot_top + plot_h + 22, name, size=12, anchor="middle"))
            last = c + half
    for j, s in enumerate(series):
        runs, run = [], []
        for i, v in enumerate(s["values"]):
            if v is None or run and next_step(xs[run[-1]], step) and next_step(xs[run[-1]], step) < xs[i]:
                runs, run = runs + [run], []  # a missing month breaks the line instead of being drawn over
            if v is not None:
                run.append(i)
        runs = [r for r in runs + [run] if r]
        for r in runs:
            if len(r) > 1:
                out.append(f'<path fill="none" stroke="{SERIES[j]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" d="M' + "L".join(f"{px(i):.1f} {py(s['values'][i]):.1f}" for i in r) + '"/>')
        dots = {i for r in runs if len(r) == 1 for i in r} | ({runs[-1][-1]} if runs else set()) | ({i for r in runs for i in r} if len(xs) <= 24 else set())
        out += [f'<circle cx="{px(i):.1f}" cy="{py(s["values"][i]):.1f}" r="4" fill="{SERIES[j]}" stroke="{SURFACE}" stroke-width="2"/>' for i in sorted(dots)]
    spots = sorted(py(v) for _, v in ends if v is not None)
    if all(b - a >= 15 for a, b in zip(spots, spots[1:])):  # labels at the ends only when they do not collide
        for (_, v), s in zip(ends, series):
            if v is not None:
                i = max(k for k, u in enumerate(s["values"]) if u is not None)
                if i == len(xs) - 1:
                    out.append(words(px(i) + 9, py(v) + 4.5, fmt(v, unit, short=True), INK))
    for i, x in enumerate(xs):
        a = (px(i - 1) + px(i)) / 2 if i else px(0) - 6
        b = (px(i + 1) + px(i)) / 2 if i < len(xs) - 1 else px(i) + 12
        lines = [[SERIES[j], s["name"], fmt(s["values"][i], unit)] for j, s in enumerate(series)]
        hit = tip(when(x, step), lines) if len(xs) <= 60 else tip(when(x, step), lines).replace(' tabindex="0"', "")  # the table reads better than 400 tab stops
        out.append(f'<g {hit}><rect x="{a:.1f}" y="{plot_top}" width="{b - a:.1f}" height="{plot_h}" fill="transparent"/><line class="cross" x1="{px(i):.1f}" x2="{px(i):.1f}" y1="{plot_top}" y2="{plot_top + plot_h}" stroke="{MUTED}" stroke-width="1" opacity="0"/></g>')
    return out, plot_top + plot_h + 32
