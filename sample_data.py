"""Build a small simulated shop in data/sample.duckdb: same seven tables as thelook_ecommerce, no Google account needed.

Google publishes the generator of thelook_ecommerce under Apache-2.0:
https://github.com/GoogleCloudPlatform/public-datasets-pipelines/tree/main/datasets/thelook_ecommerce
This downloads its three input lists (products, places, distribution centers) and follows its rules in SQL, with fewer customers.
The numbers are NOT the ones behind the published eval scores. Those need load_data.py.
"""
import hashlib
import os
import tempfile
import urllib.request

import duckdb

import llm

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sample.duckdb")
SOURCE = ("https://raw.githubusercontent.com/GoogleCloudPlatform/public-datasets-pipelines/bc9c0ee38ddfe12376e2084829bebf4a14732b28/"
          "datasets/thelook_ecommerce/pipelines/_images/run_thelook_kub/data/")
FILES = {"distribution_centers.csv": "6d9ba37bdb2d56fbeb04a51c624e2e788ea33b6f281d22b4751896068bdd0fa6",
         "products.csv": "26107d3ac2d0acf08499eab4d81e2acc692abf2ed5d9518076b62568a39d50c0",
         "world_pop.csv": "badcfab15919706bb7f20bf0a02f509904c450d88f84fd18043cfdfdab41f419"}
USERS = 20_000
GHOSTS = 5  # visits without an order, per customer


def choose(*options):
    """SQL that picks one of (value, weight) at random. `r` must be a column that holds random()."""
    total, seen, sql = sum(w for _, w in options), 0, "CASE"
    for value, weight in options[:-1]:
        seen += weight
        sql += f" WHEN r < {seen / total} THEN {value!r}"
    return f"{sql} ELSE {options[-1][0]!r} END"


BROWSER = choose(("Chrome", 50), ("Safari", 20), ("Firefox", 20), ("IE", 5), ("Other", 5))
VISIT_SOURCE = choose(("Email", 45), ("Adwords", 30), ("YouTube", 10), ("Facebook", 10), ("Organic", 5))
IP = "concat_ws('.', 1 + floor(random() * 223)::INT, floor(random() * 256)::INT, floor(random() * 256)::INT, 1 + floor(random() * 254)::INT)"
URI = ("CASE event_type WHEN 'product' THEN '/product/' || product_id WHEN 'department' THEN '/department/' || lower(department) || '/category/' "
       "|| replace(lower(category), ' ', '') || '/brand/' || replace(lower(coalesce(brand, '')), ' ', '') ELSE '/' || event_type END")

STEPS = [
    "CREATE TABLE distribution_centers AS SELECT id, name, latitude, longitude, 'POINT(' || longitude || ' ' || latitude || ')' AS distribution_center_geom "
    "FROM read_csv('{dir}/distribution_centers.csv')",
    "CREATE TABLE products AS SELECT id, cost, category, name, brand, retail_price, department, sku, distribution_center_id FROM read_csv('{dir}/products.csv') ORDER BY id",
    "CREATE TEMP TABLE shelf AS SELECT *, row_number() OVER (PARTITION BY department ORDER BY id) - 1 AS n, count(*) OVER (PARTITION BY department) AS size FROM products",
    "CREATE TEMP TABLE places AS SELECT * REPLACE (sum(population) OVER (ORDER BY line) / sum(population) OVER () AS population) FROM "
    "(SELECT row_number() OVER () AS line, country, state, city, postal_code, latitude, longitude, population::DOUBLE AS population "
    "FROM read_csv('{dir}/world_pop.csv', all_varchar = true))",
    # customers sign up evenly since 2019, with a small extra wave in the last week
    f"CREATE TEMP TABLE people AS SELECT i AS id, random() AS place, random() < 0.5 AS man, 12 + floor(random() * 59)::BIGINT AS age, random() AS r, random() AS orders_r, "
    "CASE WHEN random() < 0.975 THEN TIMESTAMPTZ '2019-01-01 00:00:00+00' + to_seconds(floor(random() * epoch({now} - TIMESTAMPTZ '2019-01-01 00:00:00+00'))) "
    f"ELSE {{now}} - to_seconds(floor(random() * 7 * 86400)) END AS created_at, floor(random() * 20)::INT AS f, floor(random() * 20)::INT AS l, floor(random() * 900 + 100)::INT AS street FROM range(1, {USERS + 1}) t(i)",
    "CREATE TABLE users AS SELECT id, first_name, last_name, lower(first_name || last_name) || id || '@example.com' AS email, age, gender, state, street_address, postal_code, city, country, "
    "latitude, longitude, traffic_source, created_at, 'POINT(' || longitude || ' ' || latitude || ')' AS user_geom FROM (SELECT p.id, "
    "(CASE WHEN man THEN ['James','John','Robert','Michael','David','Daniel','Paul','Mark','Adam','Omar','Lucas','Jan','Peter','Tom','Ali','Leo','Max','Ben','Sam','Noah'] "
    "ELSE ['Mary','Anna','Emma','Laura','Sara','Julia','Eva','Maria','Lucy','Nina','Lea','Zoe','Ida','Amy','Kate','Rosa','Mia','Ella','Nora','Lina'] END)[f + 1] AS first_name, "
    "['Smith','Jones','Brown','Garcia','Miller','Davis','Lopez','Wilson','Moore','Taylor','Lee','Clark','Lewis','Walker','Hall','Young','King','Wright','Hill','Green'][l + 1] AS last_name, "
    "age, CASE WHEN man THEN 'M' ELSE 'F' END AS gender, w.state, street || ' Main Street' AS street_address, w.postal_code, w.city, w.country, w.latitude::DOUBLE AS latitude, "
    "w.longitude::DOUBLE AS longitude, " + choose(("Search", 70), ("Organic", 15), ("Facebook", 6), ("Email", 5), ("Display", 4)) + " AS traffic_source, p.created_at "
    "FROM people p ASOF JOIN places w ON p.place <= w.population) ORDER BY id",
    "CREATE TEMP TABLE basket AS SELECT u.id AS user_id, u.man, u.created_at + to_seconds(floor(random() * greatest(epoch({now} - u.created_at), 1))) AS created_at, random() AS r, random() AS size_r, "
    "random() * 3 AS ship, random() * 5 AS deliver, random() * 3 AS back FROM people u, range(CASE WHEN orders_r < 0.2 THEN 0 WHEN orders_r < 0.7 THEN 1 WHEN orders_r < 0.9 THEN 2 WHEN orders_r < 0.95 THEN 3 ELSE 4 END)",
    "CREATE TABLE orders AS SELECT row_number() OVER (ORDER BY user_id, created_at) AS order_id, user_id, status, gender, created_at, "
    "CASE WHEN status = 'Returned' THEN created_at + to_seconds(floor((ship + deliver + back) * 86400)) END AS returned_at, "
    "CASE WHEN status IN ('Shipped', 'Complete', 'Returned') THEN created_at + to_seconds(floor(ship * 86400)) END AS shipped_at, "
    "CASE WHEN status IN ('Complete', 'Returned') THEN created_at + to_seconds(floor((ship + deliver) * 86400)) END AS delivered_at, num_of_item FROM (SELECT *, CASE WHEN man THEN 'M' ELSE 'F' END AS gender, "
    + choose(("Shipped", 30), ("Complete", 25), ("Processing", 20), ("Cancelled", 15), ("Returned", 10)) + " AS status, "
    "CASE WHEN size_r < 0.7 THEN 1 WHEN size_r < 0.9 THEN 2 WHEN size_r < 0.95 THEN 3 ELSE 4 END::BIGINT AS num_of_item FROM basket) ORDER BY order_id",
    "CREATE TEMP TABLE sold AS SELECT row_number() OVER (ORDER BY order_id, line) AS id, * FROM (SELECT o.*, line, random() AS pick, random() AS r, 1 + (random() < 0.5)::INT + (random() < 0.2)::INT AS unsold, "
    "o.created_at - to_seconds(floor(random() * 4 * 3600)) AS moment, uuid()::VARCHAR AS session_id FROM orders o, range(o.num_of_item) t(line))",
    "CREATE TEMP TABLE picked AS SELECT s.*, p.id AS product_id, p.cost, p.category, p.name, p.brand, p.retail_price, p.department, p.sku, p.distribution_center_id, "
    "sum(unsold + 1) OVER (ORDER BY s.id) - unsold AS inventory_item_id "
    "FROM sold s JOIN shelf p ON p.department = CASE WHEN s.gender = 'M' THEN 'Men' ELSE 'Women' END AND p.n = floor(s.pick * p.size)",
    "CREATE TABLE order_items AS SELECT id, order_id, user_id, product_id, inventory_item_id::BIGINT AS inventory_item_id, status, moment AS created_at, shipped_at, delivered_at, returned_at, "
    "retail_price AS sale_price FROM picked ORDER BY id",
    "CREATE TABLE inventory_items AS SELECT (inventory_item_id + k)::BIGINT AS id, product_id, CASE WHEN k = 0 THEN moment - to_seconds(floor(random() * 60 * 86400)) "
    "ELSE TIMESTAMPTZ '2020-01-01 00:00:00+00' + to_seconds(floor(random() * epoch({now} - TIMESTAMPTZ '2020-01-01 00:00:00+00'))) END AS created_at, CASE WHEN k = 0 THEN moment END AS sold_at, cost, "
    "category AS product_category, name AS product_name, brand AS product_brand, retail_price AS product_retail_price, department AS product_department, sku AS product_sku, "
    "distribution_center_id AS product_distribution_center_id FROM picked, range(unsold + 1) t(k) ORDER BY id",
    # visits that ended in an order, then visits that did not
    "CREATE TEMP TABLE visits AS SELECT user_id, session_id, moment, place, r, product_id, department, category, brand, CASE WHEN num_of_item = 1 THEN ['home','department','product','cart','purchase'] "
    "ELSE flatten(list_transform(range(num_of_item), lambda x: ['department','product','cart'])) || ['purchase'] END AS steps FROM picked JOIN (SELECT id AS pid, place FROM people) ON pid = user_id",
    f"INSERT INTO visits SELECT NULL, uuid()::VARCHAR, moment, place, g.r, p.id, p.department, p.category, p.brand, "
    "CASE floor(kind * 4) WHEN 0 THEN ['product','cart','cancel'] WHEN 1 THEN ['department','product','cart'] WHEN 2 THEN ['product'] ELSE ['department','product'] END FROM "
    "(SELECT random() AS place, random() AS r, random() AS kind, random() AS pick, random() < 0.5 AS man, TIMESTAMPTZ '2019-01-01 00:00:00+00' + to_seconds(floor(random() * epoch({now} - TIMESTAMPTZ '2019-01-01 00:00:00+00'))) AS moment "
    f"FROM range({USERS * GHOSTS})) g JOIN shelf p ON p.department = CASE WHEN g.man THEN 'Men' ELSE 'Women' END AND p.n = floor(g.pick * p.size)",
    f"CREATE TEMP TABLE visitors AS SELECT v.*, w.city, w.state, w.postal_code, {BROWSER} AS browser, {IP} AS ip_address, random() AS source_r FROM visits v ASOF JOIN places w ON v.place <= w.population",
    f"CREATE TABLE events AS SELECT row_number() OVER () AS id, user_id, sequence_number, session_id, moment + to_seconds((sequence_number - 1) * 90) AS created_at, ip_address, city, state, postal_code, browser, "
    f"{VISIT_SOURCE.replace('r <', 'source_r <')} AS traffic_source, {URI} AS uri, event_type FROM (SELECT *, unnest(steps) AS event_type, generate_subscripts(steps, 1) AS sequence_number FROM visitors)",
]


def fetch(folder):
    for name, digest in FILES.items():
        with urllib.request.urlopen(SOURCE + name, timeout=60, context=llm.tls()) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"{name} is not the file this was written for. Nothing was built.")
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)


def build(path, folder):
    con = duckdb.connect(path)
    con.execute("SET TimeZone = 'UTC'")
    con.execute("SET threads = 1")  # one thread and a fixed seed: the same shop every time, up to today's date
    con.execute("SELECT setseed(0.42)")
    now = con.execute("SELECT now()").fetchone()[0].isoformat()
    for sql in STEPS:
        con.execute(sql.replace("{dir}", folder.replace("'", "''")).replace("{now}", f"TIMESTAMPTZ '{now}'"))
    counts = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("users", "orders", "order_items", "products", "inventory_items", "events", "distribution_centers")}
    con.close()
    return counts


def main():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        fetch(folder)
        new = DB + ".new"
        if os.path.exists(new):
            os.remove(new)
        counts = build(new, folder)
    os.replace(new, DB)  # only a finished shop takes the place of the old one
    print("Simulated shop ready:", ", ".join(f"{n:,} {t}" for t, n in counts.items()))


if __name__ == "__main__":
    main()
