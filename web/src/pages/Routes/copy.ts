import { plural } from "@kit"
import type { RouteStatus } from "@/lib/api"

export const ROUTES_COPY = {
  pageTitle: "Moje trasy",
  subtitle: "Trasy, které už aplikace vygenerovala, od nejnovějších.",
  newRouteButton: "Nová trasa",
  statusLabels: {
    proposed: "Navržená",
    chosen: "K běhu",
    ran: "Záznam nahrán",
    learned: "Poučeno",
  } satisfies Record<RouteStatus, string>,
  filter: {
    label: "Stav:",
    all: "Vše",
  },
  statusHints: {
    proposed: "Aplikace ji vygenerovala.",
    chosen: "Vybral jsi ji a čeká na tvůj záznam běhu.",
    ran: "Běh je rozebraný, zbývá odpovědět na otázky.",
    learned: "Odpovědi jsou uložené a podle nich se plánují další trasy.",
  } satisfies Record<RouteStatus, string>,
  card: {
    uploadRun: "Nahrát běh",
    openJob: "Zobrazit v mapě",
    downloadGpx: "GPX",
    noGpx: "GPX soubor už na disku není.",
    landmarksLabel: "Kolem:",
    ascent: (meters: number) => `Stoupání ${Math.round(meters)} m`,
  },
  empty: {
    title: "Zatím tu nic není",
    body: "Vygeneruj první trasy a objeví se tady i se svým názvem a stavem.",
  },
  loadFailed: "Seznam tras se nepodařilo načíst.",
  waitingBanner: (count: number) =>
    `Čeká na záznam: ${count} ${plural(count, "trasa", "trasy", "tras")}`,
  waitingBannerHint: "Po doběhu nahraj soubor z Garminu a trasa se vyhodnotí.",
} as const

export function formatRouteDate(iso: string | null | undefined): string {
  if (!iso) return ""
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ""
  return date.toLocaleDateString("cs-CZ", { day: "numeric", month: "numeric", year: "numeric" })
}
