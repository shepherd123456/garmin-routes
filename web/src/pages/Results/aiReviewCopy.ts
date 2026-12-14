export const AI_REVIEW_COPY = {
  title: "AI hodnocení tras",
  intro:
    "Jazykový model porovná nalezené trasy podle tvého zadání a řekne, kterou běžet a proč. " +
    "Ptá se přes AI bránu na tomto počítači a posílá jen čísla o trasách (délka, zeleň, povrch, " +
    "překryv…), žádnou adresu ani polohu.",
  ask: "Ohodnotit trasy",
  pending: "Dva modely hodnotí trasy, obvykle do půl minuty…",
  pendingBest:
    "Nejsilnější modely hodnotí trasy, mohou potřebovat až dvě minuty…",
  retry: "Zkusit znovu",
  secondOpinion: "Důkladnější názor",
  secondOpinionHint: "Zeptá se jen nejsilnějších modelů AI brány; trvá déle.",
  best: "Doporučeno",
  showOnMap: "Na mapě",
  stored: "uložené hodnocení",
  bestModels: "nejsilnější modely",
  gateDown:
    "AI brána teď neodpovídá. Spusť ji ve vedlejším okně: cd ..\\ai_gate; uv run ai-gate serve",
  noModels: "AI brána běží, ale žádný model teď nemůže odpovědět.",
  spending: (calls: number, costUsd: number, weekCalls: number) =>
    `Útrata AI této aplikace: dnes ${calls} ${calls === 1 ? "dotaz" : calls >= 2 && calls <= 4 ? "dotazy" : "dotazů"}` +
    ` (${costUsd.toFixed(2)} USD), za 7 dní ${weekCalls}.`,
  paidOn: "Placené modely jsou povolené (strop hlídá AI brána).",
  scoreLabel10: (score: string) => `Hodnocení ${score} z 10`,
  opinionsBy: (models: string[]) =>
    models.length > 1
      ? `Hodnotily ${models.length} modely: ${models.join(", ")}`
      : `Hodnotil ${models[0]}`,
  scoresDetail: (scores: number[]) =>
    scores.length > 1 ? `jednotlivě ${scores.join(" a ")}` : "",
  disagree: "Modely se neshodly, kterou trasu běžet:",
  pickBy: (model: string, route: string) => `${model} doporučuje ${route}`,
  tableColumn: "AI",
  tableColumnHint: "Hodnocení jazykovým modelem (1–10)",
  selectedLine: (score: string, verdict: string) =>
    `AI ${score}/10: ${verdict}`,
} as const
