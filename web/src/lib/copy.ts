export const copy = {
  generate: {
    title: "Naplánovat běžecké okruhy",
    subtitle: "Vyber místo startu, vzdálenost a typ trasy.",
    step1Title: "1. Odkud poběžíš?",
    step2Title: "2. Jak daleko?",
    step3Title: "3. Jaký typ trasy?",
    submitButton: "Najít trasy",
    submittingButton: "Spouštím hledání...",
    submitDisabledHint: "Nejprve vyber místo startu (vyhledej adresu nebo klikni do mapy).",
    submitError: "Nepodařilo se spustit generování tras.",
    start: {
      searchLabel: "Adresa nebo místo startu",
      searchPlaceholder: "Např. Olomouc, Praha nebo 49.5938, 17.2509",
      searchButton: "Hledat",
      searchingButton: "Hledám...",
      emptyQueryError: "Zadej adresu, název místa nebo souřadnice 'lat, lon'.",
      notFoundError: "Nic jsme nenašli. Zkus název upřesnit nebo klikni přímo do mapy.",
      searchFailedError: "Vyhledání místa se nezdařilo.",
      resultsHeading: "Výsledky hledání (vyber jeden):",
      selectedPrefix: "Vybráno:",
      mapHint: "Klikni kamkoli do mapy pro nastavení startu",
    },
    distance: {
      quickLabel: "Rychlá volba vzdálenosti",
      quickKm: (km: number) => `${km} km`,
      rangeSummary: (minKm: number, maxKm: number) =>
        `Rozsah vzdálenosti: ${minKm.toFixed(1)} – ${maxKm.toFixed(1)} km`,
    },
    advanced: {
      toggle: "Pokročilé",
      rangeSliderLabel: "Rozsah vzdálenosti (km)",
      minKmLabel: "Minimum (km)",
      maxKmLabel: "Maximum (km)",
      stepsLabel: "Počet délkových kroků (1–5)",
      variantsLabel: "Varianty na krok (1–3)",
      toleranceLabel: "Tolerance délky",
      minReachLabel: "Min. poměr dosahu",
      radiusLabel: "Okruh mapy (m, volitelné)",
      radiusPlaceholder: "Automaticky",
      countryLabel: "Země (ISO kód)",
      countryPlaceholder: "např. cz",
      useLearningLabel: "Zohlednit moje běhy při hledání",
      useLearningHelp:
        "Aplikace se vyhne místům, kde jsi opakovaně stál, nebo ses tomu vyhnul. " +
        "Vypni, když chceš trasu bez minulých zkušeností.",
    },
    terrain: {
      label: "Kopce",
      options: {
        any: "Je mi to jedno",
        flat: "Spíš rovina",
        hilly: "Spíš kopce",
      },
      help: "Vybírá podle stoupání z volných výškových dat. Bez internetu se volba neuplatní.",
    },
    profiles: {
      nature: {
        title: "Příroda a parky",
        description: "Upřednostní lesy, parky a nezpevněné cesty mimo silnice.",
      },
      mixed: {
        title: "Mix",
        description: "Vyvážená kombinace zeleně, stezek a klidných ulic.",
      },
      far: {
        title: "Co nejdál od startu",
        description: "Zavede tě co nejdál od výchozího bodu s minimem návratů.",
      },
    },
    dataAvailability: {
      missingNotice:
        "Pro tuto zemi se musí jednorázově stáhnout mapa (asi 950 MB, zhruba 20 minut). Stane se to automaticky po spuštění.",
      readyNotice: "Mapová data jsou připravená",
      buildingNotice: "Mapová data pro tuto zemi se právě stahují a připravují.",
    },
    validation: {
      startRequired: "Vyber místo startu vyhledáním adresy nebo kliknutím do mapy.",
      minDistance: "Minimální vzdálenost je 3 km.",
      maxDistance: "Maximální vzdálenost je 50 km.",
      maxGteMin: "Maximální vzdálenost musí být alespoň rovna minimální.",
      profilesRequired: "Vyber alespoň jeden typ trasy.",
      toleranceMin: "Min. 0.01",
      toleranceMax: "Max. 0.50",
      reachMin: "Min. 0",
      reachMax: "Max. 0.50",
      radiusMin: "Min. 1000 m",
      radiusMax: "Max. 50000 m",
    },
  },
  data: {
    title: "Mapová data",
    subtitle: "Lokální mapové podklady OpenStreetMap podle zemí pro rychlé generování tras.",
    loading: "Načítám stav mapových dat...",
    loadError: "Nepodařilo se načíst stav mapových dat.",
    retry: "Zkusit znovu",
    emptyTitle: "Zatím tu nejsou žádná mapová data",
    emptyDescription:
      "Mapové podklady se stáhnou automaticky při prvním plánování trasy v dané zemi.",
    pollingHint:
      "Probíhá stahování mapových dat, stav se automaticky aktualizuje každých 5 sekund.",
    sizeLabel: "Velikost",
    builtAtLabel: "Vytvořeno",
    staleAfterDays: 90,
    staleHint: (days: number) =>
      `Mapa je stará ${days} dní. Cesty, stavby a uzavírky se mezitím mohly změnit, obnov ji.`,
    unknownDate: "—",
    unknownSize: "—",
    refreshButton: "Obnovit data",
    refreshingButton: "Spouštím...",
    states: {
      ready: "Připraveno",
      building: "Stahuje se",
      missing: "Chybí",
      error: "Chyba",
    },
    confirmDialog: {
      title: (country: string) => `Obnovit mapová data (${country.toUpperCase()})?`,
      description:
        "Stažení a příprava mapových dat trvá zhruba 20 minut. Chceš obnovu opravdu spustit?",
      cancel: "Zrušit",
      confirm: "Obnovit data",
    },
    buildStartedToast: (country: string) =>
      `Obnova mapových dat pro ${country.toUpperCase()} byla spuštěna.`,
    buildFailedToast: "Nepodařilo se spustit obnovu mapových dat.",
  },
} as const
