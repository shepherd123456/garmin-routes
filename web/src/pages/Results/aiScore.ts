/** "8" or "7,5": the averaged AI score the Czech way. */
export function formatScore(score: number): string {
  return Number.isInteger(score)
    ? String(score)
    : score.toFixed(1).replace(".", ",")
}

export function scoreClass(score: number): string {
  if (score >= 8) return "bg-emerald-600 text-white"
  if (score >= 5) return "bg-amber-500 text-white"
  return "bg-rose-600 text-white"
}
