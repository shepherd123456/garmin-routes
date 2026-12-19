# Co garmin-routes potřebuje od AI brány

garmin-routes (port 8004) je nový klient brány: `client: "garmin-routes"`, jen bezplatné modely,
pokud uživatel nezapne `GARMIN_ROUTES_AI_ALLOW_PAID`. Klient je `src/garmin_routes/ai/gate.py`, od 19. 12. 2026 tenká vrstva nad knihovnou gate-client.

## Co dnes volá

| Kdy | Volání | Velikost (17 tras) |
|---|---|---|
| „Ohodnotit trasy“ | `POST /api/ai/complete-json/batch`, 1 otázka, `opinions: 2`, `background: false`, `deadline_s: 60` | asi 3 000 tokenů vstupu a 1 500 výstupu na názor |
| „Důkladnější názor“ | totéž s `quality: "best"`, `deadline_s: 120` | totéž |
| „Shrnout běh“ | `POST /api/ai/complete-json`, `background: false`, `deadline_s: 60`, `max_output_tokens: 900` | asi 2 000 vstupu |
| Návrh k poznámce | `POST /api/ai/complete-json`, `deadline_s: 30`; s `GARMIN_ROUTES_AI_NOTES_LOCAL` `only_providers: ["local"]`, `deadline_s: 300` | pod 1 000 |
| Stav a útrata | `GET /api/ai/health`, `GET /api/ai/economy?days=7&client=garmin-routes` | |

Odpovědi se ukládají a stejný dotaz se neposílá dvakrát.

## Stav (14. 12. 2026)

- Bod 1: hotový v bráně, commit `11b4322`. 503 `paused` s `retry_after_s` platí u každého dotazu i u
  názoru v dávce. Ověřeno naostro: v dávce s `quality: "best"` přišel přetížený názor jako
  `{"kind": "unavailable", "reason": "paused", "retry_after_s": 60}`. 502 `failed` teď znamená, že
  nějaký povolený model v pauze není: garmin-routes říká „Zkus to znovu“.
- Bod 2: stažen (14. 12. 2026). garmin-routes posílá modelu jen čísla a obrázek trasy by
  potřeboval změnu pravidel soukromí, o které rozhoduje uživatel. Bez skutečného použití se nedělá.
- Bod 3: hotový. README brány i CLAUDE.md brány (commit `b16524a`) jmenují garmin-routes s portem 8004;
  session brány garmin-routes nemění.

## 1. Přetížení poskytovatele jako 503 i bez `quality: "best"`

Zjištěno 14. 12. 2026 dopoledne: dotaz s `quality: "best"` skončil po 66 s odpovědí
`502 {"kind": "failed", "message": "Všechny modely selhaly: gemini/gemini-4-hydrogen → overloaded:
Google Gemini: HTTP 503 This model is currently experiencing high demand…; gemini/gemini-3.6-flash →
overloaded: …; 5× v pauze"}`.

Commit brány `340f866` to vyřešil pro `quality: "best"`: `complete_json` v `src/ai_gate/api/ai.py`
po `LlmError` zavolá `_all_paused(request, strong)` a vrátí 503 `paused` s `retry_after_s`.
Pro dotaz bez `quality` (a tedy pro názory v dávce `/complete-json/batch`) je ale `strong` prázdné,
`_all_paused` vrátí `None` a zůstává 502 `failed` bez `retry_after_s`. Příčina je v
`src/model_chain/chain.py`: `LlmUnavailable` vznikne jen při `tried == 0`. Když se řetěz zeptal
aspoň jednoho modelu a všechny selhaly jen přechodně (`overloaded`, `network`, `server`,
`rate_limit`, `quota`), je to `LlmError`.

Návrh: totéž pro každý dotaz. Po `LlmError`, která není `LlmTimeout` ani `RequestTooLarge`, zjistit,
jestli jsou teď v pauze všechny modely řetězu, které by tomuto dotazu směly odpovědět (stejné
filtry: `avoid_*`, `only_providers`, `allow_paid`). Pokud ano, vrátit 503 `paused` s `retry_after_s`
do konce nejkratší pauzy. Pozor: `TEMPORARY_KINDS` v `model_chain/base.py` obsahuje i `bad_output`,
`too_large`, `blocked` a `model_gone`, takže se jako podmínka celý nehodí.

V době žádosti posílalo běžné „Ohodnotit trasy“ dávku se dvěma názory bez `quality` a 502 bralo
jako selhání, takže uživatel viděl „Hodnocení se nepodařilo“ místo „zkus to za N s“. `quality: "best"`
má jen „Důkladnější názor“.

## 2. Obrázek na vstupu `complete-json` (nízká priorita, nápad)

Pro hodnocení tvaru okruhu (pěkné kolo, nebo kličkování) by stačil obrázek čáry trasy na bílém
pozadí, bez podkladové mapy a bez souřadnic. Návrh: `images: [{mime, base64}]` u `complete-json`.
Odpoví jen modely, které obrázky čtou (podle katalogu brány), jinak 503 `no_model`.
Dokud to brána neumí, garmin-routes posílá jen čísla.

## 3. Seznam klientů a portů

`README.md` a `CLAUDE.md` brány vyjmenovávají klienty PS, MS, MRA a porty 8000–8003. Přibyl
garmin-routes s portem 8004.
