Use exact paths with forward slashes. Focused edits, new files under 250 lines. Run no commands. Tests offline.

TASK: language model suggests how to file a runner's own note (cloud, OpenAI-compatible, Gemini Flash).
1. src/garmin_routes/learning/advisor.py: ChatAdvisor.suggest(note, facts) -> Suggestion(label, permanence, summary). POST {base}/chat/completions, temperature 0.1, parse JSON tolerantly. Never send coordinates or filenames; never log key or URL.
2. api/settings.py: llm_api_key (GEMINI_API_KEY / GARMIN_LLM_API_KEY), llm_base_url, llm_model (default gemini-3.8-flash).
3. POST /api/runs/{run_id}/events/{event_id}/suggest: 503 without advisor, 404 unknown, 502 on model error; saves nothing. Disabled in public mode. /api/health returns llm: bool.
4. Frontend: after saving the own note, ask for a suggestion; show summary + label + permanence; "Ano, zapamatovat" saves it, "Ne" keeps only the note. Any failure silently keeps the note.
5. Tests with a fake session / mocked api; no network.
