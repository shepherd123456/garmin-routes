Use exact paths with forward slashes. Focused edits, new files under 250 lines. Run no commands. Tests offline.

TASK: plain-language learning report and acceptance criteria.
1. src/garmin_routes/learning/report.py: build_report(store) -> level none/early/good (good from 3 finished runs), headline, avoid[], prefer[], switched_off, next_step (Czech, no jargon). LearningStore.count_done_runs().
2. GET /api/learned/report (private only).
3. Learned page: report card first; map and table behind a "Podrobnosti po místech" details element.
4. docs/ACCEPTANCE.md lists criteria AC-xx with a test each; tests/test_acceptance.py checks every named test exists and tests the report.
