# Co garmin-routes potřebuje od AI brány

garmin-routes volá bránu jako `client: "garmin-routes"` (port aplikace 8004). Dnes používá
`POST /api/ai/complete-json` (hodnocení tras s `quality: "best"`, pak bez něj; návrh k poznámce),
`GET /api/ai/health` a `GET /api/ai/economy`. Nic z níže uvedeného není nutné pro to, co už běží.

## 1. Přetížený poskytovatel jako 503, ne 502 `failed` (zjištěno 14. 12. 2026)

Dotaz s `quality: "best"` skončil 502 `failed` se zprávou „gemini-4-hydrogen → overloaded: HTTP 503
high demand; gemini-3.6-flash → overloaded …; 5× v pauze“. Podle `AI_ECONOMY.md` znamená 502 `failed`
„zkusit později; opakovaně = hlásit“, kdežto přetížení je dočasné stejně jako `paused`. Návrh:
když všechny modely selžou jen přetížením nebo pauzou, vrátit 503 `unavailable` s `reason:
"overloaded"` a `retry_after_s`. garmin-routes si zatím pomáhá sám: po jakémkoli selhání
`quality: "best"` se zeptá znovu bez něj.

## 2. Obrázek na vstupu `complete-json` (nízká priorita)

Pro hodnocení vzhledu trasy (kudy vede, jestli dělá smysluplný okruh, nebo kličkuje) by stačil
obrázek trasy bez podkladové mapy a bez souřadnic: jen čára na bílém pozadí. Návrh: pole
`images: [{mime, base64}]` u `complete-json`, odpoví jen modely, které obrázky čtou (Gemini Flash,
Llama 4 u Groq), jinak 503 `no_model`. Dokud to brána neumí, garmin-routes posílá jen čísla.

## Co garmin-routes použije z toho, co brána už umí

- `POST /api/ai/complete-json/batch` s `opinions: 2`: dvě nezávislá hodnocení od různých
  poskytovatelů a průměr skóre. Spolehlivější pořadí za dvojnásobek dotazů.
- `POST /api/text/similar` (bez tokenů, na procesoru): seskupení vlastních poznámek běžce, které
  znamenají totéž („semafor u Billy“, „čekal jsem na zelenou“), než se z nich učí.
- `only_providers: ["local"]` (Ollama): volba „poznámky jen na tomto počítači“ pro návrh k poznámce.
  Pomalé (minuty), ale text neodejde.
