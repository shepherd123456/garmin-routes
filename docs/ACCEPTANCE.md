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
| AC-06 | Model nikdy neposílá souřadnice ani názvy souborů a je vypnutý ve veřejném režimu. | tests/test_advisor.py::test_the_advisor_asks_the_gate_with_the_note_and_facts_but_no_place |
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
| AC-17 | Seznam tras ukazuje jen stavy, které existují. | web/src/pages/Generate/components/RoutesDetails.test.tsx::filters the cards by status |
| AC-18 | AI hodnocení tras posílá jen čísla o trasách a přání běžce, nikdy polohu, adresu, názvy míst ani souborů. | tests/test_route_review.py::test_the_question_carries_measures_and_wishes_but_nothing_that_locates_the_runner |
| AC-19 | Stejné trasy se modelu nepošlou dvakrát; „Důkladnější názor" se ptá jen nejsilnějších modelů. | tests/test_route_review.py::test_the_review_is_kept_and_not_asked_twice |
| AC-20 | Veškerá AI jde přes AI bránu: projekt nemá vlastní klíče ani SDK poskytovatelů. | tests/test_no_own_ai.py::test_the_project_has_no_ai_provider_of_its_own |
| AC-21 | Výsledky tras ukazují AI hodnocení, doporučenou trasu a útratu AI. | web/src/pages/Results/AiReviewCard.test.tsx::asks for a review and shows the scores, the pick and the spending |
| AC-22 | Trasy hodnotí dva modely různých poskytovatelů najednou; skóre se průměruje a neshoda v doporučení se ukáže. | tests/test_route_review.py::test_two_providers_answer_at_once_and_their_scores_are_averaged |
| AC-23 | Minus, který přesné porovnání se zadáním nepotvrdí (délka, překryv, zatáčky, šířka, povrch, čekání), se zahodí. | tests/test_route_review.py::test_cons_that_the_checks_do_not_confirm_are_dropped |
| AC-24 | AI shrnutí běhu posílá jen čísla a druhy událostí, nikdy polohu, soubor ani poznámky. | tests/test_run_review.py::test_the_facts_carry_numbers_and_kinds_but_nothing_that_locates_the_run |
| AC-25 | S `GARMIN_ROUTES_AI_NOTES_LOCAL=1` čte poznámky jen model na tomto počítači. | tests/test_advisor.py::test_notes_can_stay_on_this_computer |
| AC-26 | Tabulka tras ukazuje skóre AI a řadí podle něj. | web/src/pages/Results/RoutesTable.test.tsx::shows the scores and sorts by them, unscored loops last |
| AC-27 | Záznam s body po několika sekundách (chytrý záznam Garmin) nevypadá jako stání. | tests/test_learning.py::test_sparse_recording_still_has_speed |
| AC-28 | Přepočet záznamu zachová odpovědi u stejných míst a odpověď o místě i u zmizelé události. | tests/test_learning.py::test_reanalysis_keeps_answers_at_the_same_place |
| AC-29 | Hvězdičky běhu jen mírně posunou jeho úseky (nejvýš 30 % potvrzené odpovědi), nikdy úsek nezavřou. | tests/test_learn_planner.py::test_stars_nudge_the_edges_of_a_run_weakly |
| AC-30 | Potvrzená odpověď k úseku má vždy přednost před hvězdičkami. | tests/test_learn_planner.py::test_a_confirmed_answer_wins_over_stars |
| AC-31 | AI hodnocení tras vidí hvězdičky dřívějších běhů jen jako čísla, bez polohy a názvů. | tests/test_route_review.py::test_the_runners_stars_go_to_the_review_as_numbers_only |
| AC-32 | Každá trasa má stoupání a klesání z výškových dlaždic; šum na rovině stoupání nepřidá. | tests/test_elevation.py::test_climb_ignores_noise_and_counts_real_hills |
| AC-33 | Bez výškových dat (bez internetu) se trasy vygenerují, jen bez převýšení. | tests/test_elevation.py::test_voids_and_failed_downloads_give_no_height |
| AC-34 | Tabulka tras ukazuje stoupání, jen když ho trasy mají, a řadí podle něj. | web/src/pages/Results/RoutesTable.test.tsx::shows the climb only when the loops have it and sorts by it |
| AC-35 | Přání „Spíš rovina“ / „Spíš kopce“ vybere z kandidátů rovinatější, resp. kopcovitější okruh. | tests/test_terrain.py::test_the_planner_picks_the_flat_or_the_hilly_loop_as_wished |
| AC-36 | Bez výškových dat se přání terénu přeskočí, trasy se vygenerují a průběh to řekne. | tests/test_terrain.py::test_without_elevation_the_wish_is_skipped_and_said |
| AC-37 | AI hodnocení zná přání terénu a kontrola kódu označí trasu, která mu neodpovídá. | tests/test_terrain.py::test_the_review_checks_the_climb_against_the_wish |
| AC-38 | Formulář posílá zvolený terén (výchozí „Je mi to jedno“). | web/src/pages/Generate/GeneratePage.test.tsx::submits address on Enter, auto-selects single result, and navigates on job creation |
| AC-39 | Místo označené na mapě běhu se přichytí na úsek běhu a plánovač se podle něj učí (líbilo / nepříjemné). | tests/test_marks.py::test_a_mark_snaps_to_the_run_and_teaches_the_planner |
| AC-40 | Značku daleko od trasy nebo u běhu bez uložených úseků aplikace odmítne a řekne proč. | tests/test_marks.py::test_a_mark_far_from_the_run_or_on_an_old_analysis_is_refused |
| AC-41 | Přepočet záznamu značky zachová jako vlastní značky běžce. | tests/test_marks.py::test_a_reanalysis_keeps_the_marks_as_the_runners_own |
| AC-42 | Na stránce běhu jde místo označit kliknutím do mapy a značku zase smazat. | web/src/pages/Runs/RunPage.test.tsx::marks a place on the map and deletes the mark again |
| AC-43 | Formulář nabízí šířku cest, vyhnutí se měkkým povrchům a plynulost; nedotčený posílá výchozí hodnoty plánovače. | web/src/pages/Generate/GeneratePage.test.tsx::sends the planner's defaults for width, surface and turns when left untouched |
| AC-44 | Vybraná trasa ukáže nejužší úsek (i že je odhadnutý) a zatáčky na km, jen když je trasa má. | web/src/pages/Results/SelectedRouteBar.test.tsx::shows the narrowest section, whether it is estimated, and the turns |
| AC-45 | Sbalený oddíl „Jak to funguje“ na hlavní stránce provede pěti kroky od hodinek do aplikace a Garmin Connect otevře bezpečně v novém okně. | web/src/pages/Generate/components/GuideDetails.test.tsx::opens Garmin Connect in a new window, safely |
| AC-46 | Nahrávání běhu má návod krok za krokem v okně. | web/src/pages/Upload/UploadPage.test.tsx::opens the step-by-step guide in a dialog |
| AC-47 | Chyba nahrávání se vysvětlí česky, s tlačítky „Zkusit znovu“ a „Otevřít návod“, bez JSON a kódů. | web/src/pages/Upload/UploadPage.test.tsx::explains a refused upload in plain words with a retry and the guide |
| AC-48 | Pruh „4 kroky“ zvýrazní krok podle stavu dat a po skrytí zůstane skrytý. | web/src/components/HowItWorksStrip.test.tsx::stays hidden after dismissal, also after a re-render |
| AC-49 | Úklid starých úloh nesmaže plán trasy, kterou si běžec vybral. | tests/test_api_runner.py::test_old_jobs_with_a_chosen_route_are_kept |
| AC-50 | Spouštěč pro Windows zůstane otevřený při chybě a zná port, na kterém server běží. | tests/test_launcher.py::test_start_ps1_keeps_czech_text_and_the_server_port_setting |
| AC-51 | Okruh nemá malé smyčky (kolečko kolem bloku kratší než 1 km, odbočka tam a zpět nebo návrat podél téže ulice do čtvrtiny okruhu); větší okruh kolem něčeho zůstane. | tests/test_route_shape.py::test_generated_loops_have_no_small_loops |
| AC-52 | Okruh nikdy nevede do placeného nebo uzavřeného areálu (ZOO, zábavní park, vstup za poplatek nebo soukromý), ale okolo; veřejná pěšina přes areál zůstane. | tests/test_route_shape.py::test_loops_never_enter_a_zoo_but_run_around_it |
| AC-53 | Cesta pod mostem se s mostem nespojí uprostřed (ani když je most zakreslen po částech): na most se jde jen po jeho koncích, rampou nebo schody. Dálnici nelze přejít v úrovni. | tests/test_route_shape.py::test_a_street_under_a_bridge_never_joins_it_in_the_middle |
| AC-54 | Blízko vnitřní hranice Schengenu nabídne profil „co nejdál“ aspoň jeden okruh do sousední země a zpět a řekne, do které. | tests/test_borders.py::test_far_offers_a_loop_over_an_internal_border |
| AC-55 | Vnější hranici Schengenu překročí trasa kteréhokoli profilu jen na hraničním přechodu, který pouští chodce. | tests/test_borders.py::test_an_external_border_is_crossed_only_at_a_crossing_point_for_walkers |

## Ručně před předáním (nejde automatizovat)

1. Čistá instalace: `uv sync`, spuštění serveru, první generování po stažení dlaždic mapy.
2. Skutečný záznam z hodinek: nahrát, odpovědět na otázky, ověřit, že se místo objeví v „Co se naučilo".
3. Další trasa po „poučení": místo z bodu 2 se obchází, nebo je to ve zprávě vysvětleno.
4. Běžící AI brána (`..\ai_gate`, port 8000): vlastní poznámka vrátí návrh a „Ohodnotit trasy" vrátí hodnocení; bez brány se aplikace chová normálně a řekne, jak bránu spustit.
