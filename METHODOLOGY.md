# Methodology

Two targets were set before any code: 90 to 95% correct on a fixed question set, and the same answer every time a question is asked.

## Data and questions

- Data: Google's public `bigquery-public-data.thelook_ecommerce` (7 tables, about 180,000 order items), copied once into a local DuckDB file. Read-only, UTC.
- Questions: 50 in `evals/questions.yaml`, written the way people ask in Slack ("what % of customers come back and order again?"): 16 easy, 18 medium, 16 hard. Each has a written definition and answer-key SQL.
- Golden layer: a glossary of business terms and 17 certified metrics in OpenMetadata. The metrics cover 38 questions. The other 12 are held out on purpose: there the agent writes its own SQL, which shows how it does on everything nobody defined.

## Scoring

```mermaid
flowchart LR
    Q["Question"] --> AG["Agent"] --> S1["Agent's last<br/>successful SQL"]
    Q --> K["Answer-key SQL"]
    S1 --> RUN[("Same database")]
    K --> RUN
    RUN --> CMP{"Same values?"}
    CMP -- yes --> OK["Correct"]
    CMP -- no --> NO["Wrong"]

    classDef gold fill:#f3e7c4,stroke:#a8862f,color:#3b2f1a
    classDef plain fill:#eef1f5,stroke:#7d8797,color:#1f2733
    class K,OK gold
    class Q,AG,S1,RUN,CMP,NO plain
```

`eval.py` runs the agent's final query and the answer-key query on the same database and compares the values, not the text. Column names are ignored, numbers match within 0.05, and row order counts only for rankings. `rescore.py` re-scores every saved run offline; it reproduces every number here. It sets the clock to the moment each run was saved, because "last 30 days" gives another answer every day.

## How the layer was built, step by step (Claude Sonnet 5.5)

| Step | Correct of 50, three runs | Accuracy |
|---|---|---|
| Schema only | 38, 38, 39 | 77% |
| + glossary as a text file | 45, 46, 46 | 91% |
| + glossary from OpenMetadata, terms sorted alphabetically | 43, 43, 42 | 85% |
| + glossary from OpenMetadata, terms in file order | 45, 45, 44 | 89% |
| + 17 certified metrics | 47, 46, 46 | 93% |
| + month filters and period comparison in the metric tool | 48, 49, 47 | 96% |

Sorting the same definitions alphabetically put "Revenue" last, and the agent began counting returned items as sold. Order is information.

## All models, same test

Same 50 questions, prompt, tools, limits and scorer, medium effort everywhere. Covered = 38 questions with a metric x 3 runs; held out = 12 x 3.

| Model | Schema only | Golden layer | Covered | Held out |
|---|---|---|---|---|
| DeepSeek V4 Flash | 22, 23, 19 (43%) | 42, 42, 45 (86%) | 109/114 | 20/36 |
| DeepSeek V4 Pro | 26, 26, 27 (53%) | 47, 47, 48 (95%) | 114/114 | 28/36 |
| Grok 4.7 | 28, 32, 33 (62%) | 47, 49, 49 (97%) | 114/114 | 31/36 |
| GPT 6.3 Astra | 35, 37, 35 (71%) | 50, 50, 50 (100%) | 114/114 | 36/36 |
| Claude Sonnet 5.5 | 38, 38, 39 (77%) | 48, 49, 47 (96%) | 114/114 | 30/36 |
| Claude Opus 5.5 | 41, 39, 40 (80%) | 50, 50, 50 (100%) | 114/114 | 36/36 |
| Gemini 4 Neon | 41, 40, 42 (82%) | 50, 50, 50 (100%) | 114/114 | 36/36 |

With three runs, a difference of one question is noise. Every miss with the golden layer is on a held-out question, except DeepSeek V4 Flash, which also picks wrong metric options on 4 covered questions.

How the models were called: Claude and DeepSeek through their APIs with the same tool-use loop. Gemini (Antigravity CLI) and GPT and Grok (Grok Build CLI) have no tool-use API, so each turn is one call that returns a JSON action (`run_sql`, `query_metric` or `answer`), and the same code runs it. The CLIs add their own instructions to every call (about 25,000 tokens for Antigravity, 49,000 for Grok Build). Failed CLI calls stop a run; they are never scored as wrong.

The page (`app.py`) came after these runs. It calls the same agent with the same prompt, tools and limits, and draws charts from the rows of the last query once the agent is done. It refuses SQL that is not a single SELECT and stops a query after 60 seconds. The eval did neither.

## Checking the answer key

The answer key was written with Claude. The dataset ships no answers, so two checks stand in for an outside key.

```mermaid
flowchart LR
    D["Written definitions<br/>+ glossary + schema"] --> K1["Answer key<br/>(Claude)"]
    D --> K2["Independent key<br/>DeepSeek V4 Pro"]
    D --> K3["Independent key<br/>Gemini 4 Neon"]
    K1 --> C{"Compare<br/>50 answers"}
    K2 --> C
    K3 --> C
    C --> R["47 and 49 of 50 agree<br/>3 disagreements reviewed"]

    classDef gold fill:#f3e7c4,stroke:#a8862f,color:#3b2f1a
    classDef plain fill:#eef1f5,stroke:#7d8797,color:#1f2733
    class R gold
    class D,K1,K2,K3,C plain
```

- Stable: the key ran 3 times with identical answers, frozen in `evals/gold_answers.json`.
- Independent: `crosscheck.py` gave DeepSeek and Gemini each definition without the key's SQL. Results in `evals/crosscheck/`.
- q48: DeepSeek filtered on a department name that does not exist. Key stands.
- q39, q50: both other keys read "last month" by the order's date, the key and all metrics by the item's date. The glossary wording is loose; the key stands, and the golden-layer agents got both right.
- q30 ("how many products have never been sold?"): 74 products were never ordered, and another 223 were ordered but every item was cancelled or returned. The agents see the glossary, where "sold" excludes those, so both 74 and 297 are accepted.

## Limitations

- The metrics were written with the 50 questions in view, so covered questions are close to a guaranteed pass. The 12 held-out questions are the honest test.
- One public dataset, one database engine, three runs per setup.
- Relative dates ("last month") follow the day of the run, and Google updates the dataset, so a fresh copy gives slightly different numbers. The method reproduces; the exact values depend on the copy.
