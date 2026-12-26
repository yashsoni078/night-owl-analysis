# Local handoff inventory

This code-only handoff contains:

- `.gitignore`
- `README.md` and `questions.md` — supplied dataset description and analytical brief
- `run_analysis.py` — local analysis and dashboard generator
- `test_analysis.py` — boundary and database tests
- `memo_print.py` — printable memo HTML generator
- `outputs/queries.sql` — the 12 supporting SQL queries
- `SHARING_REVIEW.md` and `HANDOFF.md` — exposure and handoff notes

No raw data, SQLite database, dashboard, results, or CFO memo is included. To reproduce results, authorized users must separately provide the seven inputs named in `SHARING_REVIEW.md` in this folder; then run `python run_analysis.py` and `python -m unittest -v test_analysis`. The analysis generates an `outputs/` directory; the allowlist ignores generated outputs except `outputs/queries.sql`. Review the precise staged contents and business confidentiality before any later publication.
