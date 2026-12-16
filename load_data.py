"""Copy thelook_ecommerce from BigQuery's public datasets into data/thelook.duckdb.

Reads with tabledata.list (list_rows), which BigQuery does not bill as a query.
Auth: Application Default Credentials, or the gcloud CLI token if ADC is not set.
"""
import os
import subprocess
import sys

import duckdb
from google.cloud import bigquery

SOURCE = "bigquery-public-data.thelook_ecommerce"
TABLES = ["distribution_centers", "events", "inventory_items", "order_items", "orders", "products", "users"]
DB = os.path.join(os.path.dirname(__file__), "data", "thelook.duckdb")


def client():
    project = os.environ.get("GCP_PROJECT") or subprocess.run(
        ["gcloud", "config", "get-value", "project"], capture_output=True, text=True).stdout.strip()
    try:
        return bigquery.Client(project=project)
    except Exception:
        from google.oauth2.credentials import Credentials
        token = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
        return bigquery.Client(project=project, credentials=Credentials(token))


def main():
    bq = client()
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = duckdb.connect(DB)
    for name in TABLES:
        table = bq.get_table(f"{SOURCE}.{name}")
        arrow = bq.list_rows(table).to_arrow(create_bqstorage_client=False)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM arrow")
        local = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        status = "ok" if local == table.num_rows else "MISMATCH"
        print(f"{name:22} bigquery={table.num_rows:>10,} local={local:>10,} {status}", flush=True)
        if status != "ok":
            sys.exit(1)
    con.close()


if __name__ == "__main__":
    main()
