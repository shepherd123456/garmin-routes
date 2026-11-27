export const LEARNED_COPY = {
  pageTitle: "Co se naučilo",
  subtitle: "Místa, která si aplikace z tvých běhů zapamatovala a při plánování se jim vyhýbá.",
  switchLabel: "Zohlednit moje běhy při hledání",
  switchHelp:
    "Aplikace se vyhne místům, kde jsi opakovaně stál, nebo ses tomu vyhnul. " +
    "Vypni, když chceš trasu bez minulých zkušeností.",
  empty: {
    title: "Zatím se nic nenaučilo",
    body: "Nahraj první běh a odpověz na pár otázek. Tady pak uvidíš, co si aplikace zapamatovala.",
    action: "Nahrát běh",
  },
  report: {
    avoids: "Obchází",
    prefers: "Preferuje",
    off: (count: number) => `Vypnuto: ${count}`,
    details: "Podrobnosti po místech",
  },
  loadFailed: "Poznatky se nepodařilo načíst.",
  actionFailed: "Změnu se nepodařilo uložit.",
  map: "Mapa poznatků",
  table: {
    kind: "Druh",
    place: "Místo",
    strength: "Síla",
    runs: "Běhů",
    date: "Naposledy",
    actions: "Akce",
    disable: "Vypnout",
    enable: "Zapnout",
    remove: "Smazat",
    off: "vypnuto",
  },
  kinds: {
    stop: "Zastavení",
    blocked: "Neprůchodné",
    junction: "Nejasná křižovatka",
    unpleasant: "Nepříjemný povrch",
    liked: "Oblíbený úsek",
  },
} as const

export const LEARNED_COLORS = {
  stop: "#dc2626",
  blocked: "#dc2626",
  junction: "#7c3aed",
  unpleasant: "#ea580c",
  liked: "#16a34a",
  disabled: "#94a3b8",
} as const
