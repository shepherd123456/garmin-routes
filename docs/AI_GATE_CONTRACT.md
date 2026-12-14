# Co garmin-routes používá z AI brány

Tohle je smlouva pro test brány: když se něco z toho změní, garmin-routes se rozbije. Klient je
`src/garmin_routes/ai/gate.py`, `client: "garmin-routes"`. Modelu nikdy nejdou souřadnice, místa ani
názvy souborů, jen čísla o trasách a bězích.

## Hlavička

`Authorization: Bearer <token>` jen tehdy, když je token nastavený. Bez tokenu klient odmítne
adresu brány mimo tento počítač.

## `POST /api/ai/complete-json`

Používá ho „Shrnout běh“ a návrh k poznámce.

Tělo:
- Vždy: `system`, `user`, `schema` (JSON Schema odpovědi), `client`, `deadline_s` (30–300), `background` (false).
- Jen když má hodnotu: `max_output_tokens` (900), `temperature`, `quality` (`"best"`; `"any"` se neposílá), `wait_s` (nejvýš MAX_WAIT_S), `avoid_models`, `only_providers` (`["local"]` u lokálních návrhů), `prefer_other_provider` (true).
- `allow_paid: true` jen se zapnutým `GARMIN_ROUTES_AI_ALLOW_PAID`. Ve výchozím stavu chybí.

Odpověď 200: `{data: {...}, model: "poskytovatel/model", provider?, notes?: [str]}`. `data` musí být
objekt. Když chybí `provider`, bere se z `model` před lomítkem. Klient čeká `deadline_s + wait_s + rezerva`.

## `POST /api/ai/complete-json/batch`

Používá ho „Ohodnotit trasy“ a „Důkladnější názor“ (`quality: "best"`, `deadline_s` 120).

Tělo:
- `items: [{id: "q", system, user, schema}]`, vždy jedna položka.
- `opinions: 2` (klient ořízne na 1–5).
- Volby jako výše: bez `wait_s` a bez `only_providers`.

Odpověď 200: `{results: [{answers: [{data, model, provider?, notes?}], failed: [{kind, reason?, retry_after_s?, message?}]}]}`.
Klient čte jen `results[0]`. Názor, který selhal, se překládá podle `kind` stejně jako chyby níže.
Klient čeká `2 × deadline_s + rezerva`, protože názor, který selže u prvního poskytovatele, se ptá znovu jinde.

## Chyby (tělo `{detail: {kind, reason?, retry_after_s?, message?}}`)

| Stav | `kind` / `reason` | Co uvidí uživatel |
|---|---|---|
| 503 | `reason: "no_model"` | brána nemá model, který smí odpovědět |
| 503 | jiné (`unavailable`, `paused`, `no_other_model`) | „Všechny modely jsou teď vytížené“ s časem z `retry_after_s`, jinak z hlavičky `Retry-After` |
| 502 | `kind: "timeout"` | žádný model neodpověděl včas |
| 502 | `kind: "failed"` | „Zkus to znovu“ (nějaký povolený model není v pauze) |
| 413 | `too_large` | dotaz je moc velký |
| 422 | `reason: "unknown_provider"` | brána nezná poskytovatele (lokální model) |
| 401, 403, 404 | | token nebo špatná adresa |

`kind` v `failed` u dávky se převádí na stav takto: `unavailable` a `no_other_model` → 503,
`timeout` a `failed` → 502, `too_large` → 413, `bad_request` → 422.

## `GET /api/ai/health`

Při jiném stavu než 200 nebo při chybě sítě klient bere bránu jako nedostupnou. Čte se jen
`chain: [{available: bool, paused_until?, in_chain?}]`: počet modelů, které mohou odpovědět hned
na běžný dotaz. Model s `in_chain: false` brána dává jen dotazům `quality: "best"`, proto se nepočítá.

## `GET /api/ai/economy?days=N&client=garmin-routes`

Čte se `days: [{day: "YYYY-MM-DD", clients: [{client, calls, paid_calls, tokens_in, tokens_out, cost_usd}]}]`.
Bere se jen řádek s `client == "garmin-routes"`, `days` je 7 (web), nebo podle `garmin-tools ai --days`.
