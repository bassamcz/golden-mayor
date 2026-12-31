<p align="center">
  <img src="docs/banner.svg" alt="Golden Mayor: a pixel mayor leaning on a cane, standing on golden land in front of a city at night" width="100%">
</p>

<p align="center">
  <b>Ask your data a question. Get the official number.</b><br>
  An AI data analyst agent that uses the metrics your business agreed on.<br>
  With them, all seven models I tested got better, by 18 to 43 points.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-1f3a5f">
  <img alt="Database tested on DuckDB 2.0" src="https://img.shields.io/badge/DB%20tested%20on-DuckDB%202.0-d4a017">
  <img alt="Eval: 50 business questions, 7 models, 3 runs each" src="https://img.shields.io/badge/eval-50%20questions%20%C2%B7%207%20models%20%C2%B7%203%20runs%20each-2e7d32">
</p>

## The problem

Ask an AI "what was revenue last month?" and it guesses. Are returns included? Order date or ship date? Tomorrow it can guess differently.

## The fix

Write each metric down once, with its SQL. The agent has to use that one. When no metric fits, it writes its own SQL and tells you so.

```mermaid
flowchart TD
    Q["Business question<br/><i>what was revenue last month?</i>"]
    OM[("OpenMetadata<br/>glossary + certified metrics")]
    A["AI agent<br/>reads the definitions first"]
    QM["query_metric<br/>certified SQL, the model only picks filters"]
    RS["run_sql<br/>fallback when no metric fits"]
    DB[("Database, read-only")]
    ANS["Answer<br/>the number and the SQL behind it"]

    Q --> A
    OM -- definitions --> A
    A -- a metric fits --> QM
    A -- nothing fits --> RS
    QM --> DB
    RS --> DB
    DB --> ANS

    classDef gold fill:#f3e7c4,stroke:#a8862f,color:#3b2f1a
    classDef plain fill:#eef1f5,stroke:#7d8797,color:#1f2733
    class OM,QM gold
    class Q,A,RS,DB,ANS plain
```

<p align="center"><img src="docs/page-chart.png" alt="The page answering 'Orders per month in 2026' with a line chart, marked as a certified metric" width="100%"></p>

You get the number, a chart when there is more than one row, and the SQL behind it. Code draws the charts, not the AI.

## Does it work?

I asked seven models 50 business questions, three times each, with and without the agreed metrics.

<p align="center"><img src="docs/scores.svg" alt="Accuracy per model, with the schema only and with the golden layer" width="100%"></p>

Every model got better, by 18 to 43 points. The metrics mattered more than the model.

**The harder test:** 12 of the questions have no metric, so the agent writes its own SQL. Three models got all 36 tries right. The weakest got 20.

The other 38 are close to a free pass, because I wrote the metrics knowing the questions. More in [METHODOLOGY.md](METHODOLOGY.md).

## Run it

You need Python 3.11 or newer.

```bash
git clone https://github.com/bassamcz/golden-mayor.git
cd golden-mayor
./start.sh       # then open http://127.0.0.1:8767
```

It starts with a small made-up clothing shop, so its numbers differ from the test above. Use Claude Code, or a key for Claude, OpenAI, Gemini or DeepSeek. I have not tried the OpenAI and Gemini keys with a real account yet.

## dbt layer

[`dbt/`](dbt) models the same shop with dbt and DuckDB: sources, staging, an order item fact, two dimensions and a monthly sales mart. One test compares the mart with the certified SQL in `metrics.yaml` (revenue, items sold, gross margin, return rate) by month, department and category, and fails if they disagree. GitHub Actions runs `dbt build` on the made-up shop. The agent still reads the raw tables.

```bash
python3.14 -m venv dbt/.venv   # any Python from 3.11 to 3.14
dbt/.venv/bin/pip install -r requirements.txt -r dbt/requirements.txt
dbt/.venv/bin/python sample_data.py
cd dbt && .venv/bin/dbt build
```

## Use your own data

Paste this into your AI agent, with the path where you cloned it:

```
Set up Golden Mayor for my data: follow ~/golden-mayor/INSTALL-WITH-AI.md
```

It works with Postgres, DuckDB, SQLite, CSV and Parquet. The AI drafts your metrics, then someone who knows the business confirms them. Until then, answers are marked as a draft.

<details>
<summary>Run the 50 questions yourself</summary>

You need Docker, the `gcloud` CLI signed in, and an Anthropic or DeepSeek API key, or the `agy` or `grok` CLI signed in.

```bash
./bootstrap.sh   # copies the real data, starts OpenMetadata on :8585, loads the metrics
export ANTHROPIC_API_KEY=...
GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py

# other models: PROVIDER=deepseek | agy | grok, with MODEL=<model id>
PROVIDER=grok MODEL=gpt-6.3-astra GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py
```

`GLOSSARY=files METRICS=files` does the same without OpenMetadata.

</details>

Built by [Bassam](https://bassam.cz). MIT licensed, see [LICENSE](LICENSE). The made-up shop follows Google's [`thelook_ecommerce` generator](https://github.com/GoogleCloudPlatform/public-datasets-pipelines/tree/main/datasets/thelook_ecommerce) (Apache-2.0).
