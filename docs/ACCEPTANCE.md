# Kritéria hotovosti (acceptance)

Aplikace je hotová, když projdou **všechny** řádky níže. Každý řádek odkazuje na test, který ho hlídá;
`tests/test_acceptance.py` ověří, že každý odkazovaný test existuje, takže kritérium nelze potichu zrušit.

Stav ověříš příkazem `uv run python -m garmin_routes.tools.acceptance` (vypíše OK/CHYBA u každého řádku a verdikt HOTOVO / NENÍ HOTOVO).

| ID | Kritérium | Test |
|----|-----------|------|
| AC-01 | Pro start a vzdálenost vznikne sada okruhů s GPX a metrikami. | tests/test_api_runner.py::test_execute_job_with_fake_core_writes_artifacts |
| AC-02 | Nahrát lze zip, FIT, FIT.GZ, GPX i TCX. | tests/test_upload_matching.py::test_zip_with_a_fit_a_gz_and_a_gpx_takes_the_first_activity |
| AC-03 | Po nahrání se ptá po jedné otázce, nejvýš na pár nejdelších míst, a lze přeskočit. | web/src/pages/Upload/UploadPage.test.tsx::asks one question at a time, saves answers and lets the runner skip |
| AC-04 | Vlastní odpověď se uloží jako poznámka a sama o sobě nic neučí. | web/src/pages/Upload/UploadPage.test.tsx::keeps an answer in the runner's own words as a note and learns nothing from it |
| AC-05 | Návrh jazykového modelu se uloží jen po potvrzení; selhání modelu poznámku neztratí. | web/src/pages/Upload/UploadPage.test.tsx::offers the model's reading of an own note and saves it only after a yes |
| AC-06 | Model nikdy neposílá souřadnice ani názvy souborů a je vypnutý ve veřejném režimu. | tests/test_advisor.py::test_the_client_sends_the_note_and_the_facts_but_no_place_or_file_name |
| AC-07 | Potvrzená místa se objeví v „Co se naučilo". | tests/test_learned_api.py::test_learned_lists_what_the_runs_taught |
| AC-08 | Naučené místo lze vypnout, zapnout a smazat; plánovač to respektuje. | tests/test_learned_api.py::test_a_switched_off_item_is_kept_but_the_planner_ignores_it |
| AC-09 | Naučené zastavení se při rovnocenné alternativě obejde. | tests/test_learn_planner.py::test_a_learned_stop_is_avoided_when_an_equal_alternative_exists |
| AC-10 | Trvale neprůchodný úsek se nepoužije nikdy. | tests/test_learn_planner.py::test_a_blocked_edge_is_never_used |
| AC-11 | Vypnuté učení dá stejný výsledek jako bez učení. | tests/test_learn_planner.py::test_switching_learning_off_gives_the_old_result |
| AC-12 | Poznatky stárnou (poločas 90 dní). | tests/test_learn_planner.py::test_items_decay_with_a_ninety_day_half_life |
| AC-13 | Zpráva „co se naučilo" říká běžnou řečí, co aplikace obchází, co preferuje a co dělat dál. | tests/test_acceptance.py::test_the_report_grows_from_nothing_to_reliable |
| AC-14 | Zpráva počítá jen zapnuté poznatky a hlásí vypnuté. | tests/test_acceptance.py::test_switched_off_items_leave_the_report |
| AC-15 | Veřejný režim vypíná osobní a drahé koncové body. | tests/test_public_mode.py::test_personal_and_costly_endpoints_are_disabled |
| AC-16 | Veřejné úlohy nikdy nepoužijí osobní učení. | tests/test_public_mode.py::test_public_jobs_never_use_personal_learning |
| AC-17 | Seznam tras ukazuje jen stavy, které existují. | web/src/pages/Routes/RoutesPage.test.tsx::filters the cards by status |

## Ručně před předáním (nejde automatizovat)

1. Čistá instalace: `uv sync`, spuštění serveru, první generování po stažení dlaždic mapy.
2. Skutečný záznam z hodinek: nahrát, odpovědět na otázky, ověřit, že se místo objeví v „Co se naučilo".
3. Další trasa po „poučení": místo z bodu 2 se obchází, nebo je to ve zprávě vysvětleno.
4. Klíč `GEMINI_API_KEY`: vlastní poznámka vrátí návrh; bez klíče se aplikace chová normálně.
