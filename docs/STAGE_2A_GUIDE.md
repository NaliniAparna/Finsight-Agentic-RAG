# Stage 2a guide: text clean-up and quality checks

## The problem

After adding TCS, Wipro and HCLTech, a check of the extracted text showed that the TCS PDF uses a font
whose character map is broken. PyMuPDF reads the characters the PDF says are there, and the PDF says the wrong thing:

| Printed in the PDF | Extracted as |
|---|---|
| ₹2,55,324 crore | `༤2ϱϱ,32ϰ crore` |
| 24.3% | `2ϰ.3й` |
| Regulation 36(3) | `Regulation ϯϲ;ϯͿ` |
| 255,324 (in a table) | `255, 3 24` |
| Revenue | `Reven u e` |

So the TCS revenue figure could not be found anywhere in the text. No search method or LLM can fix that later;
it has to be fixed at ingestion. Infosys, Wipro and HCLTech were clean.

## What Stage 2a adds

### src/finsight/ingestion/text_cleanup.py
Two levels of clean-up, run on every page before chunking.

1. **Common clean-up (all documents):** unusual space characters become normal spaces, control characters
   are removed, and ligatures such as `ﬁ` become `fi`.
2. **Broken-font repair (only documents that need it):** a fixed table maps the wrong symbols back,
   for example `ϰ` to 4, `༤` to ₹, `й` to %. Then, on lines that hold only numbers, spaces inside numbers
   are removed (`255, 3 24` becomes `255,324`). Lines of years such as `2025 2024` are left alone,
   because they are table headers.

**How a document is marked as broken:** if it contains at least 20 of the wrong digit symbols (U+03EC to U+03F5).
These characters never appear in a normal English annual report. TCS has more than 3,000; the others have none.

**Why not repair every document?** Some of the mapped characters (for example `Ě` or `Ő`) are real letters in other
languages. Repairing only when the problem is detected keeps clean documents untouched.

### src/finsight/ingestion/quality.py
Measures each document before and after clean-up:

| Measure | Meaning |
|---|---|
| broken digit symbols | digits extracted as wrong symbols |
| odd chars per 1,000 | unusual characters per 1,000 characters |
| split words per 1,000 | common words broken by a stray space ("th e", "wh ich") |
| printed page coverage | share of pages where the printed page number was found |

Warnings are logged during ingestion, and the full report is saved to `data_processed/quality_report.json`.
Any new PDF with the same problem will now be caught automatically.

### src/finsight/ingestion/diagnostics.py
Compares PyMuPDF's normal extraction with its "inhibit spaces" option on sample pages. The option stops
"Reven u e" but can glue real words together on other PDFs, so it is recommended only if it halves the split
words without creating glued words. Notebook 02 runs this on TCS and applies the result for that run.

### Printed page numbers (pdf_loader.py, improved)
Stage 1 only accepted a number on its own line, and only if it was close to the PDF page number. That missed
HCLTech (it prints "93" next to "HCLTech Annual Report 2024-25", and its printed numbers are 7 to 8 lower than
the PDF page). The new method:
1. collects candidate numbers near the top and bottom of each page, including numbers next to the report title;
2. finds the usual gap between printed and PDF page in that document (Infosys +28, Wipro +14, HCLTech -7 and -8, TCS -2);
3. accepts a page's number only if it fits one of those gaps. No guessing.

Coverage on the real reports: HCLTech 5% to 97%, Wipro 52% to 74%, TCS 90%, Infosys 87%.

### Other changes
- **Embedding cache** now also checks a fingerprint of the chunk text, not only the chunk IDs. Clean-up changes
  the text, so the cache correctly creates new embeddings.
- **Per-document option** `inhibit_spaces = true` in `config/documents.toml`.
- **Logging** now configures only the project's own logger, so Colab no longer shows messages from other
  libraries or prints lines twice.
- **Tests:** 37 (was 20), including real broken TCS lines.

## Results measured on the real extracted text (Claude's sandbox)

| Company | Broken font? | Characters replaced | Number lines fixed | Revenue figure found |
|---|---|---|---|---|
| Infosys | no | 0 | 0 | ₹1,62,990 crore: yes |
| TCS | yes | 7,362 | 2,236 | ₹2,55,324 crore: 0 before, 8 places after |
| Wipro | no | 0 | 0 | ₹890,884 million: yes |
| HCLTech | no | 0 | 0 | ₹1,17,055 crore: yes |

TCS unusual characters dropped from 6.05 to 0.29 per 1,000. Split words in TCS (about 4 per 1,000 words) are not
fixed by the clean-up; notebook 02 Step 4 tests whether the inhibit-spaces option fixes them.

## How to run
Open `notebooks/02_text_cleanup_colab.ipynb` in Colab with a T4 GPU and choose Runtime > Run all.
Notebook 02 includes ingestion, so notebook 01 does not need to be run again.

## What you can say in an interview
- "After adding more reports, I checked the extracted text and found that one PDF's font mapped digits to the
  wrong characters, so revenue figures were unreadable. I built a detection rule and a repair step, and a
  per-document quality report so the same problem is caught automatically for new PDFs."
- "I only repair documents that show the problem, so clean documents are never changed by the fix."
- "I made the embedding cache check the text itself, so cleaned text can never be paired with stale vectors."
