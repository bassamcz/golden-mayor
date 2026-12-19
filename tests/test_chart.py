"""python -m unittest discover tests    (no database, no AI, no network)"""
import datetime as dt
import math
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chart

NOW = dt.datetime(2026, 12, 19)


def month(y, m):
    return dt.datetime(y, m, 1, tzinfo=dt.timezone.utc)


def draw(show, width=720):
    """Every panel must be well-formed, with no nan and nothing outside the picture."""
    out = []
    for p in show["panels"]:
        s = chart.svg(p, width)
        root = ET.fromstring(s)
        w, h = map(float, root.get("viewBox").split()[2:])
        assert "nan" not in s and "inf" not in s, s[:200]
        for e in root.iter():
            tag = e.tag.split("}")[1]
            if tag == "text":
                size = len(e.text) * float(e.get("font-size")) * 0.5
                x = float(e.get("x")) - {"end": size, "middle": size / 2}.get(e.get("text-anchor"), 0)
                assert x >= -2 and x + size <= w + 2, (e.text, x, size, w)
            if tag == "circle":
                assert 0 <= float(e.get("cx")) <= w and 0 <= float(e.get("cy")) <= h
        out.append(s)
    return out


def names(s):
    return re.findall(r"aria-label=\"([^\"]*)\" data-tip", s)


class Pick(unittest.TestCase):
    def test_nothing_came_back(self):
        show = chart.pick(["value"], [])
        self.assertEqual((show["kind"], show["panels"]), ("none", []))
        self.assertIn("nothing matched", show["note"])

    def test_one_number_stays_a_number(self):
        show = chart.pick(["value"], [(377000.29,)], "$")
        self.assertEqual((show["kind"], show["tiles"], show["panels"]), ("number", [{"label": "", "value": "$377,000.29"}], []))

    def test_one_empty_value_is_not_zero(self):
        self.assertEqual(chart.pick(["value"], [(None,)])["kind"], "none")
        self.assertEqual(chart.pick(["value"], [(float("nan"),)])["tiles"][0]["value"], "(no value)")

    def test_one_row_with_a_name(self):
        self.assertEqual(chart.pick(["country", "value"], [("China", 33714)])["tiles"], [{"label": "China", "value": "33,714"}])
        self.assertEqual(chart.pick(["country"], [("China",)])["tiles"], [{"label": "", "value": "China"}])

    def test_months_become_a_line_in_order(self):
        show = chart.pick(["month", "value"], [(month(2026, 3), 3), (month(2026, 1), 1), (month(2026, 2), 2)], today=NOW)
        p = show["panels"][0]
        self.assertEqual((p["form"], p["series"][0]["values"]), ("line", [1, 2, 3]))
        self.assertIn("Jan 2026", draw(show)[0])

    def test_dates_written_as_text_and_as_years(self):
        self.assertEqual(chart.pick(["m", "n"], [("2026-01", 1), ("2026-02", 2)])["panels"][0]["step"], "month")
        self.assertEqual(chart.pick(["year", "n"], [(2024, 1), (2025, 2)])["panels"][0]["step"], "year")
        self.assertEqual(chart.pick(["d", "n"], [(dt.date(2026, 1, 5), 1), (dt.date(2026, 1, 6), 2)])["panels"][0]["step"], "day")

    def test_year_and_month_in_two_columns(self):
        p = chart.pick(["year", "month", "n"], [(2025, 12, 5), (2026, 1, 7)], today=NOW)["panels"][0]
        self.assertEqual((p["step"], p["series"][0]["values"]), ("month", [5, 7]))

    def test_the_running_month_is_called_unfinished(self):
        rows = [(month(2026, 11), 10), (month(2026, 12), 4)]
        self.assertIn("Dec 2026 is not over yet", chart.pick(["month", "n"], rows, today=NOW)["note"])
        self.assertEqual(chart.pick(["month", "n"], rows, today=dt.datetime(2027, 1, 2))["note"], "")

    def test_missing_month_breaks_the_line(self):
        rows = [(month(2026, m), m) for m in (1, 2, 5, 6)]
        self.assertEqual(draw(chart.pick(["month", "n"], rows, today=NOW))[0].count('fill="none" stroke='), 2)

    def test_missing_value_is_a_gap_in_a_line(self):
        rows = [(month(2026, 1), 5), (month(2026, 2), None), (month(2026, 3), 7), (month(2026, 4), 8)]
        s = draw(chart.pick(["month", "n"], rows, today=NOW))[0]
        self.assertIn("Feb 2026: (no value)", names(s))
        self.assertEqual(s.count("<circle"), 3)

    def test_missing_value_is_named_in_bars(self):
        s = draw(chart.pick(["brand", "n"], [("A", 3), ("B", None), (None, 1)]))[0]
        self.assertIn(">no value<", s)
        self.assertIn("(no value): 1", names(s))

    def test_all_missing_gives_a_table(self):
        self.assertEqual(chart.pick(["brand", "n"], [("A", None), ("B", None)])["kind"], "table")

    def test_many_categories_are_named_not_summed(self):
        show = chart.pick(["brand", "rate"], [(f"Brand {i}", 100 - i) for i in range(40)], "%")
        s = draw(show)[0]
        self.assertEqual(len(show["panels"][0]["names"]), chart.MAX_BARS)
        self.assertIn("first 15 of 40 rows", show["note"])
        self.assertNotIn("Other", s)

    def test_unsorted_categories_are_ranked_but_age_bands_are_not(self):
        self.assertEqual(chart.pick(["c", "n"], [("a", 1), ("b", 9), ("c", 4)])["panels"][0]["names"], ["b", "c", "a"])
        self.assertEqual(chart.pick(["band", "n"], [("18-25", 1), ("26-35", 9), ("36-50", 4)])["panels"][0]["names"], ["18-25", "26-35", "36-50"])

    def test_negative_bars_go_the_other_way_from_zero(self):
        s = draw(chart.pick(["c", "change"], [("up", 20), ("flat", 0), ("down", -35)], "$"))[0]
        zero = float(re.search(r'<line x1="([\d.]+)"', s)[1])
        ends = [tuple(map(float, m)) for m in re.findall(r'd="M([\d.]+) [\d.]+H([\d.]+)Q', s)]
        self.assertTrue(ends[0][1] > zero and ends[2][1] < zero and all(abs(a - zero) < 0.2 for a, _ in ends))
        self.assertIn("-$35", s)

    def test_only_negative_numbers(self):
        draw(chart.pick(["c", "n"], [("a", -5), ("b", -9)]))
        draw(chart.pick(["month", "n"], [(month(2026, 1), -5), (month(2026, 2), -9)], today=NOW))

    def test_negative_line_shows_zero(self):
        self.assertIn(">0<", draw(chart.pick(["month", "n"], [(month(2026, 1), -5), (month(2026, 2), 9)], today=NOW))[0])

    def test_all_zero(self):
        draw(chart.pick(["c", "n"], [("a", 0), ("b", 0)]))
        draw(chart.pick(["month", "n"], [(month(2026, 1), 0), (month(2026, 2), 0)], today=NOW))

    def test_two_measures_never_share_an_axis(self):
        show = chart.pick(["month", "orders", "revenue"], [(month(2026, 1), 5, 90000.5), (month(2026, 2), 6, 95000.5)], today=NOW)
        self.assertEqual([(p["title"], len(p["series"])) for p in show["panels"]], [("Orders", 1), ("Revenue", 1)])

    def test_three_groups_share_four_split_seven_are_cut(self):
        rows = lambda n: [(month(2026, m), f"g{g}", g + m) for g in range(n) for m in (1, 2, 3)]
        panels = lambda n: chart.pick(["month", "g", "n"], rows(n), today=NOW)["panels"]
        self.assertEqual([len(p["series"]) for p in panels(3)], [3])
        self.assertEqual([len(p["series"]) for p in panels(4)], [1] * 4)
        self.assertEqual(len({p["range"] for p in panels(4)}), 1)
        self.assertEqual(len(panels(7)), chart.MAX_SMALL)
        self.assertIn("6 of 7", chart.pick(["month", "g", "n"], rows(7), today=NOW)["note"])

    def test_two_categories_become_groups_with_a_legend(self):
        show = chart.pick(["country", "gender", "n"], [("CZ", "F", 1), ("CZ", "M", 2), ("DE", "F", 3)])
        self.assertEqual([s["values"] for s in show["panels"][0]["series"]], [[1, 3], [2, None]])
        self.assertIn(">F<", draw(show)[0])

    def test_four_groups_get_a_small_chart_each_on_one_scale(self):
        show = chart.pick(["source", "status", "n"], [(a, b, i + j) for i, a in enumerate("ABCDE") for j, b in enumerate("vwxyz")])
        self.assertEqual((len(show["panels"]), {p["range"] for p in show["panels"]}), (5, {(0, 8)}))
        draw(show, 340)

    def test_a_long_list_of_changes_keeps_the_losses(self):
        show = chart.pick(["c", "change"], [(f"c{i}", 30 - 2 * i) for i in range(30)])
        values = show["panels"][0]["series"][0]["values"]
        self.assertEqual((values[0], values[-1], len(values)), (30, -28, chart.MAX_BARS))
        self.assertIn("biggest ups and downs", show["note"])

    def test_rows_without_a_date_are_mentioned(self):
        show = chart.pick(["month", "n"], [(month(2026, 1), 1), (month(2026, 2), 2), (None, 9)], today=NOW)
        self.assertEqual((show["panels"][0]["series"][0]["values"], show["note"]), ([1, 2], "Rows without a date are only in the table."))

    def test_same_date_twice_is_not_drawn_as_a_line(self):
        self.assertEqual(chart.pick(["month", "n"], [(month(2026, 1), 1), (month(2026, 1), 2), (month(2026, 2), 2)], today=NOW)["kind"], "table")

    def test_ids_are_not_drawn(self):
        show = chart.pick(["product_id", "name", "n"], [(13842, "Cap", 9), (13843, "Hat", 4)])
        self.assertEqual((show["panels"][0]["names"], len(show["panels"])), (["Cap", "Hat"], 1))

    def test_ages_name_the_rows(self):
        self.assertEqual(chart.pick(["age", "customers"], [(12, 5), (13, 9)])["panels"][0]["names"], ["12", "13"])
        self.assertEqual(chart.pick(["age", "customers"], [(a, a * 2) for a in range(12, 71)])["panels"][0]["form"], "line")

    def test_comparison_draws_only_the_change(self):
        show = chart.pick(["category", "value", "current", "base"], [("Jeans", -4.5, 10, 12), ("Socks", 3, 8, 7)], "%", only="value")
        self.assertEqual([len(show["panels"]), show["panels"][0]["series"][0]["values"]], [1, [-4.5, 3]])

    def test_numbers_drawn_are_the_numbers_given(self):
        rows = [("a", Decimal("12.34")), ("b", 7), ("c", 0.5)]
        self.assertEqual(names(draw(chart.pick(["c", "n"], rows))[0]), ["a: 12.34", "b: 7", "c: 0.5"])

    def test_hostile_names_stay_text(self):
        s = draw(chart.pick(["c", "n"], [('<script>alert("x")</script>', 1), ("b' onload='x", 2)]))[0]
        self.assertNotIn("<script", s)

    def test_long_names_and_a_phone(self):
        show = chart.pick(["c", "n"], [("A very long category name that goes on and on and on", 1234567.8), ("b", -999999)], "$")
        self.assertIn("…", draw(show, 320)[0])
        draw(chart.pick(["month", "n"], [(month(2020 + y, m), 1e6 * m) for y in range(6) for m in range(1, 13)], "$", today=NOW), 320)

    def test_infinite_is_missing(self):
        self.assertEqual(chart.pick(["c", "n"], [("b", 2.0), ("a", math.inf)])["panels"][0]["series"][0]["values"], [2.0, None])


class Format(unittest.TestCase):
    def test_numbers(self):
        for args, want in {(1234.5, "$"): "$1,234.50", (11.7, "%"): "11.7%", (4.0, "days"): "4 days", (-3.2, "%"): "-3.2%", (0.0004, ""): "0.0004", (None, ""): "(no value)",
                           (2412345, "$", True): "$2.4M", (9500, "", True): "9,500", (12000, "", True): "12K", (-250000, "$", True): "-$250K", (100, "%", True): "100%", (0, "", True): "0"}.items():
            self.assertEqual(chart.fmt(*args), want, args)


if __name__ == "__main__":
    unittest.main()
