# Stage 3 guide: key financial figures in SQL

## Why this stage exists

In the old project, the answer to "What was the free cash flow growth?" was worked out from two numbers
typed into the code (`calculate_yoy_growth(25210, 35694)`). In v2, numbers come from a database that is
built from the reports themselves, and every number keeps the page it came from.

Text search is still used for questions about strategy, risks and other narrative content. Numbers from
the financial statements now come from SQL, so they are exact, and comparisons and growth rates are
worked out by the database instead of by an LLM.

## What is stored

11 metrics for each of the 4 companies, for FY 2024-25 and FY 2023-24 (each report prints the
previous year next to the current one): 88 figures in total.

| Metric | From |
|---|---|
| revenue, other_income, employee_benefit_expense, profit_before_tax, profit_for_year, profit_attributable_to_owners, eps_basic | Consolidated Statement of Profit and Loss |
| total_assets, total_equity, cash_and_cash_equivalents | Consolidated Balance Sheet |
| net_cash_from_operating_activities | Consolidated Statement of Cash Flows |

All four reports are read on the same basis: consolidated statements under Ind AS.
Amounts are stored in ₹ crore. Wipro prints ₹ million, so its figures are divided by 10, and the figure as
printed is kept in `reported_value` and `reported_unit`.

Employee numbers, dividends and margins are not statement rows, so they are not in this table. The agent
will find those through text search (they are in the test questions).

## How a figure is read

`config/financials.toml` lists, for every company and metric, the PDF page and the row label as it
appears in the cleaned text. In the text, each table cell sits on its own line:

```text
Revenue from operations     <- row label (found exactly once, or below an "after" anchor)
12                          <- note number (may be missing or blank)
2,55,324                    <- FY 2024-25
2,40,893                    <- FY 2023-24
Other income                <- next label: the row ends
```

The code accepts the row only if it holds exactly two numbers, or a note followed by two numbers.
Anything else is refused and reported as an error, never guessed:
- a label that is missing or appears twice
- a row with one number, or a run of numbers from a total printed underneath
- a pair like `12` and `2,55,324`, which is a note beside a single amount, not two years

The input is `data_processed/<company>_fy25_pages.jsonl`, the cleaned text from ingestion (Stage 2a).
Without the broken-font repair, the TCS figures could not be read at all.

## Checks before anything is stored

| Check | What it catches |
|---|---|
| complete | a company is missing a metric or a year |
| consistent | a number read from the wrong row: profit before tax must be below revenue, profit for shareholders not above profit for the year, equity and cash below total assets, EPS positive |
| matches INF-01 and others | revenue and profit must equal the figures quoted in the test questions (taken from the narrative pages) |
| growth matches | growth worked out from the statements must equal the growth printed in the report text (for example HCLTech profit +10.8%) |

All 24 checks pass. Notebook 04 refuses to write the database if any check fails.

## The database

`data_processed/financials.db` (SQLite), with a CSV copy in `financials.csv`:

```sql
CREATE TABLE financials (
    company, fiscal_year, metric, value, unit,    -- value in ₹ crore (or ₹ per share)
    reported_value, reported_unit,                -- as printed in the report
    statement, basis, pdf_page, printed_page,     -- where it came from
    source_text,                                  -- the row as read: "Revenue from operations | 2,55,324 | 2,40,893"
    PRIMARY KEY (company, fiscal_year, metric)
);
```

`query_financials(db, company, metric, fiscal_year=None)` is the function the agent will call in Stage 5.
It accepts company names in any case and common aliases ("HCL Technologies"). For an unknown company,
metric or year, it raises an error that lists the valid choices, so the agent can correct itself.

The database is built in a temporary folder and then copied to Drive, because SQLite, like ChromaDB,
can misbehave when written directly on a Google Drive mount.

## Files

| File | What it does |
|---|---|
| `config/financials.toml` | page and row label for each of the 44 company and metric pairs |
| `src/finsight/financials/extract.py` | reads a row, parses numbers, converts units |
| `src/finsight/financials/checks.py` | the four kinds of checks |
| `src/finsight/financials/store.py` | builds the database, `query_financials`, table view, CSV export |
| `tests/test_financials.py` | 30 tests: every real layout (TCS, Infosys, HCLTech rows), refusals, units, queries, checks, and a test on the real pages files that runs in Colab |
| `notebooks/04_financials_sql_colab.ipynb` | builds and checks the database, then runs example SQL |

## Findings while building

- HCLTech's PDF loses some "t" characters in the second half of the report ("atributable", "Annual Repor").
  This barely affects vector search, but it will matter for keyword search in Stage 4.
- The rupee sign is printed differently in each PDF: ₹ (Infosys, HCLTech), a backtick in TCS labels, and "H" in Wipro.

## Interview lines

- "Numbers come from SQL, not from the LLM: I extracted 88 statement figures into SQLite, each with its source page
  and row text, so every number in an answer can be cited."
- "The extractor refuses rather than guesses. It needs an exact label and a two-number row, and four kinds of checks,
  including growth rates printed in the report text, must pass before the database is written."
- "Units are normalised (Wipro reports in ₹ million, the others in ₹ crore), and the figure as printed is kept beside it."
