import { plural } from "@kit"
import type { RouteProfile } from "@/stores/ui"

export const RESULTS_COPY = {
  pageTitle: "Naplánované trasy",
  newRouteButton: "Nová trasa",
  profiles: {
    nature: "Příroda a parky",
    mixed: "Mix",
    far: "Co nejdál od startu",
  } satisfies Record<RouteProfile, string>,
  phases: {
    queued: "Čeká ve frontě",
    tile_cache: "Jednorázová příprava mapových dat",
    tiles: "Jednorázová příprava mapových dat",
    data_build: "Jednorázová příprava mapových dat",
    graph: "Načítání sítě cest",
    routing: "Hledání běžeckých okruhů",
    search: "Hledání běžeckých okruhů",
    export: "Ukládání GPX tras",
    done: "Hotovo",
    error: "Chyba",
  } as Record<string, string>,
  progress: {
    title: "Generuji trasy",
    buildingDataNote:
      "Probíhá jednorázové stažení a příprava mapových dat pro tuto zemi (zhruba 20 minut). Příští generování už bude rychlé.",
  },
  recommended: {
    title: "Doporučené trasy",
    subtitle: "Nejlepší výběr pro každý zvolený typ trasy.",
    showOnMap: "Zobrazit na mapě",
    selectedOnMap: "Vybráno na mapě",
    downloadGpx: "GPX",
  },
  map: {
    title: "Mapa tras",
    filterLabel: "Zobrazené typy:",
    resetFilters: "Zobrazit vše",
    allHiddenHint: "Všechny typy tras jsou skryté. Zapni alespoň jeden filtr.",
  },
  profile: {
    label: "Výškový profil a povrch trasy",
    surfaceLabel: "Povrch trasy",
    slider: "Místo na trase",
    climb: (ascent: string, descent: string) => `Nastoupáš ${ascent} m, naklesáš ${descent} m`,
    steepest: (grade: string, from: string, to: string) =>
      `Nejprudší stoupání ${grade} % (${from}–${to} km)`,
    height: (metres: string) => `${metres} m n. m.`,
    paved: "zpevněný povrch",
    unpaved: "nezpevněný povrch",
    heightSource: "Výšky jsou z družicového modelu terénu.",
    surfaceSource: "Kde mapa povrch neuvádí, je odhadnutý podle typu cesty.",
  },
  story: {
    title: "Co tě na trase čeká",
  },
  table: {
    title: "Všechny nalezené trasy",
    emptyFiltered: "Pro zvolené filtry nejsou žádné trasy.",
    columns: {
      profile: "Typ",
      lengthKm: "Délka",
      greenPct: "Zeleň",
      unpavedPct: "Nezpevněné",
      maxDistKm: "Max. dosah",
      overlapPct: "Překryv",
      ascentM: "Stoupání",
      narrowestM: "Nejužší úsek",
      turnsPerKm: "Zatáčky / km",
      hotspots: "Hotspoty",
      actions: "Stáhnout",
    },
    columnHints: {
      narrowestM: "Šířka nejužší cesty na trase. Většinou je to odhad podle typu cesty.",
      turnsPerKm:
        "Kolik výraznějších změn směru (nad 45°) připadá na kilometr. Méně znamená " +
        "plynulejší běh. Ostré zatáčky jsou nad 90°.",
    },
    widthEstimated: "odhad",
    widthEstimatedHint:
      "Většina cest na trase nemá šířku zapsanou v mapě, odhadujeme ji podle typu cesty.",
    sharpTurns: (perKm: string) => `z toho ostrých ${perKm}`,
    downloadGpx: "GPX",
  },
  downloads: {
    downloadAllZip: "Stáhnout vše (.zip)",
  },
  states: {
    notFoundTitle: "Úloha nebyla nalezena",
    notFoundDescription:
      "Toto generování tras neexistuje nebo už vypršelo (výsledky se uchovávají 7 dní).",
    backHome: "Naplánovat novou trasu",
    errorTitle: "Generování tras selhalo",
    retry: "Zkusit znovu",
    emptyTitle: "Nenašli jsme žádné vhodné okruhy",
    emptyDescription:
      "Zkus posunout bod startu, zvětšit toleranci délky nebo upravit požadovanou vzdálenost.",
  },
  guide: {
    title: "Jak dostat trasu do hodinek Garmin",
    subtitle: "Vybranou GPX trasu nahraješ do hodinek během chvilky.",
    steps: [
      "Stáhni si soubor .gpx u vybrané trasy (nebo celý balíček .zip).",
      "Otevři Garmin Connect na webu (Trénink a plánování → Trasy → Importovat) nebo soubor otevři v mobilní aplikaci Garmin Connect.",
      "Ulož trasu a odešli ji do hodinek přes tlačítko Odeslat do zařízení.",
    ],
  },
  selected: {
    runThisRoute: "Poběžím tuto trasu",
    preparing: "Připravuji…",
    renameOpen: "Přejmenovat trasu",
    renameLabel: "Vlastní název trasy",
    renameSave: "Uložit",
    renameCancel: "Zrušit",
    renameFailed: "Název se nepodařilo uložit.",
    chooseFailed: "Trasu se nepodařilo označit jako vybranou.",
    crossesBorder: (country: string) =>
      country === "?"
        ? "Vede přes státní hranici a zpět. Vezmi si doklad totožnosti."
        : `Vede přes hranici a zpět (${countryName(country)}). Vezmi si doklad totožnosti.`,
    smallLoops: (count: number) =>
      count === 1
        ? "Pozor: na trase zůstala 1 malá smyčka (bez ní se okruh najít nepodařilo)"
        : `Pozor: na trase zůstaly malé smyčky (${count}), bez nich se okruh najít nepodařilo`,
    expectedStop: (seconds: number) => `Odhad zdržení na křižovatkách: ${Math.round(seconds)} s`,
    learnedItems: (count: number) =>
      `${plural(count, "Zohledněn", "Zohledněny", "Zohledněno")} ${count} ` +
      `${plural(count, "poznatek", "poznatky", "poznatků")} z dřívějších běhů`,
  },
  runDialog: {
    title: "Jdeme běžet",
    subtitle: "GPX se právě stahuje. Zbývají tři kroky.",
    step1: "1. Pošli trasu do hodinek",
    step1Help:
      "Garmin Connect v počítači: Tréning, Trasy, Importovat, vyber stažené GPX a pak " +
      "Odeslat do zařízení. Nebo zkopíruj soubor přes USB do složky GARMIN/NewFiles.",
    step2: "2. Běž",
    step2Help: "V hodinkách spusť navigaci po trase a běž ji podle plánu.",
    step3: "3. Po doběhu nahraj záznam",
    step3Help:
      "Vrať se sem a nahraj soubor z Garminu. Aplikace trasu pozná, porovná plán se " +
      "skutečností a naučí se, kde ses zdržel.",
    uploadLink: "Nahrát běh",
    downloadAgain: "Stáhnout GPX znovu",
    close: "Zavřít",
  },
} as const

export function formatRoutesCountHeadline(count: number): string {
  const found = plural(count, "Nalezena", "Nalezeny", "Nalezeno")
  return `${found} ${count} ${plural(count, "trasa", "trasy", "tras")}`
}

/** "Min. šířka cest: 1,5 m" for the width the job asked for. */
export function formatMinWidthChip(metres: number): string {
  return `Min. šířka cest: ${metres.toLocaleString("cs-CZ", { maximumFractionDigits: 1 })} m`
}

/** The Czech name of a country from its ISO code ("HU" -> "Maďarsko"). */
function countryName(code: string): string {
  return new Intl.DisplayNames(["cs"], { type: "region" }).of(code) ?? code
}

export function mapErrorToPlainCzech(raw: string | null | undefined): string {
  if (!raw || !raw.trim()) {
    return "Při zpracování došlo k neočekávané chybě."
  }
  const lower = raw.toLowerCase()
  if (lower.includes("not found") || lower.includes("404")) {
    return "Požadovaná úloha nebo výsledky nebyly nalezeny."
  }
  if (lower.includes("timeout") || lower.includes("timed out")) {
    return "Výpočet nebo stahování dat trvalo příliš dlouho. Zkus to prosím znovu."
  }
  if (lower.includes("no routes") || lower.includes("no loops")) {
    return "V okolí startu se nepodařilo najít žádné okruhy splňující zadané parametry."
  }
  return raw
}
