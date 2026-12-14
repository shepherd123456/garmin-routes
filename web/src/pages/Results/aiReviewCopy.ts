export const AI_REVIEW_COPY = {
  title: "AI hodnocení tras",
  intro:
    "Jazykový model porovná nalezené trasy podle tvého zadání a řekne, kterou běžet a proč. " +
    "Ptá se přes AI bránu na tomto počítači a posílá jen čísla o trasách (délka, zeleň, povrch, " +
    "překryv…), žádnou adresu ani polohu.",
  ask: "Ohodnotit trasy",
  pending: "Model hodnotí trasy, obvykle do minuty, nejvýš dvě…",
  retry: "Zkusit znovu",
  secondOpinion: "Druhý názor",
  best: "Doporučeno",
  showOnMap: "Na mapě",
  scoreLabel: (score: number) => `Hodnocení ${score} z 10`,
  ratedBy: (model: string) => `Hodnotil ${model}`,
  stored: "uložené hodnocení",
  gateDown:
    "AI brána teď neodpovídá. Spusť ji ve vedlejším okně: cd ..\\ai_gate; uv run ai-gate serve",
  noModels: "AI brána běží, ale žádný model teď nemůže odpovědět.",
  spending: (calls: number, costUsd: number, weekCalls: number) =>
    `Útrata AI této aplikace: dnes ${calls} ${calls === 1 ? "dotaz" : calls >= 2 && calls <= 4 ? "dotazy" : "dotazů"}` +
    ` (${costUsd.toFixed(2)} USD), za 7 dní ${weekCalls}.`,
  paidOn: "Placené modely jsou povolené (strop hlídá AI brána).",
} as const
