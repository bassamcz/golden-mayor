<p align="center">
  <img src="docs/banner.svg" alt="Golden Mayor: a pixel mayor leaning on a cane, standing on golden land in front of a city at night" width="100%">
</p>

<p align="center">
  <b>Ask your data a question. Get the official number, every time it has one.</b><br>
  An AI data analyst agent that answers with your certified business metrics, and a case study in how accurate that makes it.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-1f3a5f">
  <img alt="OpenMetadata" src="https://img.shields.io/badge/OpenMetadata-2.0.5-1f3a5f">
  <img alt="LLM tested on Claude, GPT, Gemini, Grok and DeepSeek" src="https://img.shields.io/badge/LLM%20tested%20on-Claude%20%7C%20GPT%20%7C%20Gemini%20%7C%20Grok%20%7C%20DeepSeek-d4a017">
  <img alt="Database tested on DuckDB 2.0" src="https://img.shields.io/badge/DB%20tested%20on-DuckDB%202.0-d4a017">
  <img alt="Eval: 50 business questions, 7 models, 3 runs each" src="https://img.shields.io/badge/eval-50%20questions%20%C2%B7%207%20models%20%C2%B7%203%20runs%20each-2e7d32">
</p>

## The problem

Ask an AI agent "what was revenue last month?" and it writes SQL on the spot. Does revenue include returned items? Is last month by order date or ship date? The model decides, and it can decide differently tomorrow. For a business, a revenue figure that is 1% off is a wrong figure.

## The idea

Put every business definition in one place, with one SQL each, and make the agent use it. That place is the golden layer: a glossary and 17 certified metrics stored in OpenMetadata, where a business owner can read and change them.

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

You ask on a local page. One number comes back as a number, several rows also get a chart, and the SQL is one click away. Every answer says whether it came from a certified metric or from SQL the AI wrote. The AI has no part in the charts: code picks the form and draws it from the rows the query returned.

## The results

50 business questions in plain English, each with an answer key. Seven models from five vendors, each run three times with only the database schema and three times with the golden layer.

<p align="center"><img src="docs/scores.svg" alt="Accuracy per model, with the schema only and with the golden layer" width="100%"></p>

| Model | Schema only | With the golden layer |
|---|---|---|
| Claude Opus 5.5 | 80% | 100% |
| Gemini 4 Neon | 82% | 100% |
| GPT 6.3 Astra | 71% | 100% |
| Grok 4.7 | 62% | 97% |
| Claude Sonnet 5.5 | 77% | 96% |
| DeepSeek V4 Pro | 53% | 95% |
| DeepSeek V4 Flash | 43% | 86% |

- The golden layer added 18 to 43 points to every model. It mattered more than the choice of model.
- Six of seven models answered every question with a certified metric right, in every run.
- The metrics were written knowing the questions, so the 38 questions they cover are close to a guaranteed pass. The honest test is the 12 questions with no metric, where the agent writes its own SQL: 20 to 36 right out of 36, depending on the model.
- These scores are for the agent itself, before the page and the charts existed. The page sends the same prompt, tools and limits, and draws its charts after the agent has finished.
- On certified questions the agent only picks a metric and its filters. The SQL behind each metric is fixed, so the same choice always gives the same number.

How the questions, scoring and answer key were built and checked: [METHODOLOGY.md](METHODOLOGY.md).

## Run it

You need Python 3.11+.

```bash
git clone https://github.com/bassamcz/golden-mayor.git
cd golden-mayor
./start.sh       # then open http://127.0.0.1:8767
```

The page asks which AI should answer: Claude Code if you are signed in to it, or an API key for Claude, OpenAI, Gemini or DeepSeek. The eval did not measure Claude Code as the connection, or the OpenAI and Gemini keys, and those two keys were only tested against a pretend provider.

The first start builds a small simulated clothing shop. It downloads the product list from Google's [generator of `thelook_ecommerce`](https://github.com/GoogleCloudPlatform/public-datasets-pipelines/tree/main/datasets/thelook_ecommerce) (Apache-2.0) and follows its rules with 20,000 customers. Its numbers are not the ones behind the scores above.

### The full setup, for the eval

This adds Docker for OpenMetadata, and the `gcloud` CLI signed in to any Google Cloud project for a one-time copy of the real `thelook_ecommerce`. For the model: an Anthropic or DeepSeek API key, or the Antigravity (`agy`) or Grok Build (`grok`) CLI signed in.

```bash
./bootstrap.sh   # copies the data, starts OpenMetadata on :8585, loads the golden layer, self-checks
```

```bash
export ANTHROPIC_API_KEY=...
GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python agent.py "what was revenue last month?"
GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py

# other models: PROVIDER=deepseek | agy | grok, with MODEL=<model id>
PROVIDER=grok MODEL=gpt-6.3-astra GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py
```

`GLOSSARY=files METRICS=files` reads `glossary.md` and `metrics.yaml` without OpenMetadata and sends the model the same prompt.

## Use it on your own data

Paste this into your AI agent (Claude Code, Codex, Cursor), with the path where you cloned it:

```
Set up Golden Mayor for my data: follow ~/golden-mayor/INSTALL-WITH-AI.md
```

It connects a Postgres database, a DuckDB or SQLite file, or a folder of CSV or Parquet files, and drafts your metrics from what it finds. You write each definition once, but someone who knows the business has to confirm it. An AI can read your tables. It cannot know whether your revenue includes returns. Until a person puts their name on a metric, the page marks its answers as a draft.

The scores above are for this shop and these 50 questions. Ask yours, with answers you already know, before anyone relies on it.

Built by [Bassam](https://bassam.cz). MIT licensed, see [LICENSE](LICENSE).
