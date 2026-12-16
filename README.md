<p align="center">
  <img src="docs/banner.svg" alt="Golden Mayor: a pixel mayor leaning on a cane, standing on golden land in front of a city at night" width="100%">
</p>

<p align="center">
  <b>Ask your data a question. Get the official number, every time it has one.</b><br>
  A case study in making an AI data agent accurate and repeatable with a golden layer of certified business metrics.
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

<p align="center"><img src="docs/ask.svg" alt="The agent answering 'what was revenue last month?' with the certified revenue SQL" width="100%"></p>

## The results

50 business questions in plain English, each with an answer key. Seven models from five vendors, each run three times with only the database schema and three times with the golden layer.

<p align="center"><img src="docs/scores.svg" alt="Accuracy per model, with the schema only and with the golden layer" width="100%"></p>

| Model | Schema only | With the golden layer |
|---|---|---|
| DeepSeek V4 Flash | 43% | 86% |
| DeepSeek V4 Pro | 53% | 95% |
| Grok 4.7 | 62% | 97% |
| GPT 6.3 Astra | 71% | 100% |
| Claude Sonnet 5.5 | 77% | 96% |
| Claude Opus 5.5 | 80% | 100% |
| Gemini 4 Neon | 82% | 100% |

- The golden layer added 18 to 43 points to every model. It mattered more than the choice of model.
- Six of seven models answered every question with a certified metric right, in every run.
- The metrics were written knowing the questions, so the 38 questions they cover are close to a guaranteed pass. The honest test is the 12 questions with no metric, where the agent writes its own SQL: 20 to 36 right out of 36, depending on the model.
- On certified questions the agent only picks a metric and its filters. The SQL behind each metric is fixed, so the same choice always gives the same number.

How the questions, scoring and answer key were built and checked: [METHODOLOGY.md](METHODOLOGY.md).

## Run it

You need Python 3.11+, Docker, the `gcloud` CLI signed in to any Google Cloud project (for a one-time copy of Google's public `thelook_ecommerce` dataset) and one model: an Anthropic or DeepSeek API key, or the Antigravity (`agy`) or Grok Build (`grok`) CLI signed in.

```bash
git clone https://github.com/bassamcz/golden-mayor.git
cd golden-mayor
./bootstrap.sh   # copies the data, starts OpenMetadata on :8585, loads the golden layer, self-checks
```

```bash
export ANTHROPIC_API_KEY=...
GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python agent.py "what was revenue last month?"
GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py

# other models: PROVIDER=deepseek | agy | grok, with MODEL=<model id>
PROVIDER=grok MODEL=gpt-6.3-astra GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python eval.py
```

## Use it on your own data

Point `connect()` in `agent.py` at your database, write your terms in `glossary.md` and your metrics in `metrics.yaml`, add your questions with answer-key SQL to `evals/questions.yaml`, then run `./bootstrap.sh` and `eval.py`. Any model that can call tools or return JSON works, and the eval tells you how far to trust it before anyone relies on it.

Built by [Bassam](https://bassam.cz). MIT licensed, see [LICENSE](LICENSE).
