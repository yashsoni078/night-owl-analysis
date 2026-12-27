# Local sharing review

This inventory describes disclosure risks. The user approved public sharing of the dashboard and report; verify the destination and actual publication status separately.

The project inputs reside in a separate local workspace. This project-only Git handoff uses an explicit allowlist and excludes raw inputs and the database. It includes approved PDF reports and selected aggregate values in the dashboard regression test. Inspect the exact file list and contents before future sharing.

## Candidate code and documentation

- `run_analysis.py`, `test_analysis.py`, `test_dashboard.cjs`, `memo_print.py`, `SHARING_REVIEW.md`, `README.md`, `questions.md`, and `outputs/queries.sql` describe the method, brief, and local workflow. `test_dashboard.cjs` includes selected aggregate counts, net GMV and store-cost figures as regression expectations. `HANDOFF.md` records the isolated handoff's exact allowlist. Review the brief, SQL, code and figures for business confidentiality before sharing.
- The workflow requires the original seven data/cost inputs locally to reproduce the results: `orders.csv`, `customers.csv`, `stores.csv`, `riders.csv`, `experiment_assignment.csv`, `cost_sheet.json`, and `cost_rider_by_hour.csv`. They are not included in the code-only handoff.

## Derived artifacts and exposure

- `outputs/night_owl_analysis.sqlite` contains raw and staged order rows, customer and rider/store IDs, assignments, dates, financial fields, and derived user outcomes. It is a full local audit database, not an anonymized report.
- `outputs/night_owl_dashboard.html` embeds local data in the HTML itself. It includes daily city/store/hour-band/experiment-group aggregates, store IDs, store-night counts and margins, and group/city assignment counts. An audit found 2,118 daily aggregate cells with one order in the existing dashboard dataset; such cells can be identifying when combined with other knowledge. Sending the HTML sends those data, even though the dashboard has no network dependency.
- `outputs/M1_data_quality.md`, `M2_unit_economics.md`, `M2_unit_economics.csv`, `M3_answers.md`, `M4_experiment.md`, `M7_ai_judgment.md`, `CFO_memo.docx`, `CFO_memo.md`, `CFO_memo_print.html`, `CFO_memo.pdf`, and `validation.md` contain aggregated commercial and experiment results. `outputs/queries.sql` and `outputs/RUNBOOK.md` expose methodology and definitions. None should be assumed approved for release.
- `outputs/_memo_render/`, if populated, contains memo previews and should be reviewed as potentially containing the memo's results.

Before any later handoff, explicitly choose a recipient and exact file list, assess commercial sensitivity and small-cell disclosure, remove any fields that recipient should not see, inspect both visible and embedded content, and check the final archive or staged diff. The dashboard's store/date/group breakdown can expose small cells; aggregation alone does not establish anonymity.
