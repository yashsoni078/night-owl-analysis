# Local handoff inventory

This code-only handoff contains:

- `.gitignore`
- `README.md` and `questions.md` — supplied dataset description and analytical brief
- `run_analysis.py` — local analysis and dashboard generator
- `test_analysis.py` — boundary and database tests
- `test_dashboard.cjs` — dashboard tests with selected aggregate counts, net GMV and store-cost reference values
- `memo_print.py` — printable memo HTML generator
- `build_submission_report.py` — combines the generated analysis and one-page CFO memo into the submission PDF using already-installed reportlab and pypdf
- `outputs/queries.sql` — the 12 supporting SQL queries
- `outputs/CFO_memo.pdf` and `outputs/submission_report.pdf` — CFO memo and complete report with aggregate results
- `SHARING_REVIEW.md` and `HANDOFF.md` — exposure and handoff notes

No raw data, SQLite database, or dashboard is included on this branch. The PDF reports and dashboard test contain aggregate results. To reproduce results, authorized users must separately provide the seven inputs named in `SHARING_REVIEW.md` in this folder; then run `python run_analysis.py`, `python -m unittest -v test_analysis`, and `node test_dashboard.cjs`. The analysis generates an `outputs/` directory; the allowlist ignores generated outputs except the SQL and approved PDFs. Review the precise staged contents and business confidentiality before any later publication.
