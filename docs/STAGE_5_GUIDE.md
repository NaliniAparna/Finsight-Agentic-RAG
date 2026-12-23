# Stage 5 guide: the agent

## What changed from the old project

| Old project | v2 agent |
|---|---|
| Keyword rules chose the route (`if "growth" in question`) | Gemini chooses tools through function calling |
| `calculate_yoy_growth(25210, 35694)`: numbers typed into the code | Figures come from the SQLite table; a `calculate` tool does the arithmetic |
| The "abstain" route could never be reached | "Not found" is a normal answer, and it is tested on 4 unanswerable questions |
| No check of the final answer | Every answer is checked for citations and numbers before it is shown |
| A Gemini key in the notebooks | The key comes from Colab Secrets or `.env` and is never printed or saved |

## How a question is answered

```text
question -> [agent] -> tool calls? -> [tools] -> back to [agent]   (at most 6 tool calls)
                 \-> draft answer -> [check] -> passed: answer / not found
                                          \-> problems: back to [agent] once, then "unverified"
```

This is a LangGraph `StateGraph` (`src/finsight/agent/graph.py`) with three nodes.

| Tool | What it returns |
|---|---|
| `search_reports(query, company)` | 5 passages from hybrid search with reranking (the Stage 4 winner) |
| `get_financial_figure(company, metric, fiscal_year)` | statement figures from `financials.db`, with page and row |
| `compare_companies(metric, fiscal_year)` | the metric for all four companies, largest first |
| `calculate(expression)` | the exact result; only numbers, + - * / ** and brackets (parsed safely, no `eval`) |

Every passage and figure a tool returns gets an ID (S1, S2, ...). Tool errors, such as an unknown company,
go back to the model as messages listing the valid choices, so it can correct itself.

## The check (`agent/checks.py`)

1. The answer must cite at least one source, and every cited ID must have been returned by a tool for this question.
2. Every number of 10 or more in the answer must appear in a tool result. Rounding and ₹ crore/million conversions
   are allowed. Years and fiscal-year labels are ignored.

If the check fails, the model gets the list of problems and one chance to rewrite. If it fails again, the
answer is shown with status `unverified`, so it is never silently presented as checked.

## Settings (`config/settings.toml`, `[agent]`)

- `models`: Gemini models in order of preference. The client asks the API which models the key can use and
  takes the first available one. If that model's free quota runs out, it switches to the next.
- `max_tool_calls = 6`: the step limit.
- `max_check_retries = 1`, `search_results = 5`, `source_chars = 1200`, `temperature = 0`.

## How it is scored (`evaluation/answer_eval.py`)

| Measure | Questions | Passes when |
|---|---|---|
| number match | 20 figure and comparison questions | the expected key number is in the answer (rounding, ₹ million to ₹ crore, and growth within 0.1 points are accepted) |
| citation page | 24 answerable questions | a cited source is a correct page of the right report |
| correct "not found" | 4 unanswerable questions | the agent says the reports do not contain it |
| false "not found" | 24 answerable questions | counts answerable questions the agent gave up on |

Text questions are read by hand (notebook 06, Step 9).

Three questions got their statement page added to `expected_pages` (INF-01 and INF-05: page 276; HCL-05: page 338).
The figure is printed there in international digit grouping, so the first text search had missed those pages.
Stage 4's scores were computed before this change.

## Results (Colab, 22 Dec 2026, gemini-3.5-flash-lite, questions not yet reviewed)

| Measure | Result |
|---|---|
| Number match | 15 of 20 |
| Citation page | 18 of 24 |
| Correct "not found" | 4 of 4 |
| False "not found" | 1 (Wipro employees, not found by search) |
| Average per question | 1.5 tool calls, 3.3 s |

Three of the five number misses were "net profit" answered as profit for the year (including non-controlling interests) instead of profit
attributable to shareholders. The figure was right, but the definition differed; the prompt now states the definition. Four answers were
marked unverified by two check bugs (grouped citations like [S1, S2], and the day in "March 31"). Both are fixed and tested.

## Tests (`tests/test_agent.py`, 21 tests, no API key needed)

A scripted fake model plays Gemini. The tests cover:
- the calculator, including refusing names and function calls
- every tool and its error messages
- the citation check
- every route of the graph: tool and answer, failed check then fixed, failed twice (unverified), the step limit, not found, and API errors
- answer scoring
- the real google-genai request and reply types, using a fake client with no network

## Interview lines

- "The agent is a LangGraph state graph with Gemini function calling: report search, SQL figures, a company
  comparison and a safe calculator. The model chooses the tools; there are no keyword rules."
- "Every answer passes a grounding check: cited source IDs must exist, and every number must come from a tool
  result. Otherwise the agent gets one retry, and after that the answer is flagged as unverified."
- "On 28 test questions the agent matched the expected figure in 15 of 20 cases on the first run, answered all 4 unanswerable questions
  with 'not found', and took about 3 seconds per question. Reading the misses showed a metric definition issue and two check bugs, which I fixed."
- "I score the agent itself, not only retrieval: number accuracy, citation pages, and correct 'not found' on
  questions the reports cannot answer."
