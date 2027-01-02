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
      approximateHint:
        "Přesnou adresu mapa nezná. Tohle je nejbližší známá ulice nebo obec, start upřesni kliknutím do mapy.",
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
    pathWidth: {
      label: "Šířka cest",
      options: (widthM: number) =>
        widthM === 0 ? "Jakékoliv" : `Aspoň ${String(widthM).replace(".", ",")} m`,
      help:
        "Trasa nepovede po užších cestách. Šířku bereme z mapy, většinou ji ale jen " +
        "odhadujeme podle typu cesty (stezka v parku asi 1 m, chodník 1,5 m, cyklostezka 2,5 m).",
      strictNote: "Pro přísnou šířku nemusí žádná trasa vzniknout. Pak ji sniž.",
      avoidSoftLabel: "Vyhnout se trávě a blátivým cestám",
    },
    straightness: {
      label: "Zatáčky",
      options: {
        0: "Nevadí",
        1: "Méně zatáček",
        2: "Plynulá",
        3: "Co nejplynulejší",
      } as Record<number, string>,
      help: "Plynulejší trasa znamená méně brzdění, někdy ale obchází zkratky přes parky.",
      slowNote: "Hledání může trvat o něco déle.",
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
  howItWorks: {
    title: "Jak to funguje",
    steps: [
      {
        title: "Vygeneruj trasu",
        body: "Na stránce Generovat zadej, odkud poběžíš a jak daleko. Aplikace navrhne několik okruhů.",
      },
      {
        title: "Pošli ji do hodinek a běž",
        body:
          "U vybrané trasy klikni na Poběžím tuto trasu. Stáhne se soubor GPX, to je soubor " +
          "s trasou, který hodinky umí otevřít. Pošli ho do hodinek a běž.",
      },
      {
        title: "Po doběhu stáhni záznam z Garminu a nahraj ho sem",
        body: "Záznam běhu stáhneš na stránce Garmin Connect. Návod krok za krokem je níž.",
      },
      {
        title: "Aplikace se učí a příště trasu vylepší",
        body:
          "Aplikace porovná plán se skutečností a zeptá se, proč ses kde zastavil. " +
          "Další trasy pak plánuje lépe.",
      },
    ],
    current: "Teď jsi tady",
    guideLink: "Celý návod",
    dismiss: "Rozumím, skrýt",
  },
  errors: {
    requestFailed: "Aplikace na požadavek neodpověděla správně. Zkus to prosím znovu.",
    invalidInput: "Aplikace nerozuměla odeslaným údajům. Zkontroluj je a zkus to znovu.",
    retry: "Zkusit znovu",
    openGuide: "Otevřít návod",
    whatNow: "Co teď?",
    network: {
      title: "Nepodařilo se spojit s aplikací.",
      action: "Zkontroluj, že okno s aplikací stále běží, a zkus to znovu.",
    },
    tooLarge: {
      title: "Soubor je větší než 20 MB.",
      action:
        "Tak velký záznam aplikace nepřijme. V Garmin Connect zkus místo originálu export " +
        "do GPX, ten bývá menší.",
    },
    emptyFile: {
      title: "Soubor je prázdný.",
      action: "Stáhni běh z Garmin Connect znovu a nahraj nový soubor.",
    },
    badFile: {
      title: "Soubor se nepodařilo přečíst.",
      action:
        "Stáhni běh z Garmin Connect znovu (ozubené kolečko, Exportovat originál) a nahraj " +
        "ho bez rozbalování. Když to nepomůže, zkus export do GPX.",
    },
    badType: {
      title: "Tenhle typ souboru neumím.",
      action: "Hledej soubor, který končí na .zip nebo .fit. Přijmu i .gz, .gpx a .tcx.",
    },
    notFound: {
      title: "Hledaný běh nebo trasa tu už není.",
      action: "Mohl být mezitím smazaný. Otevři Moje trasy a vyber ho znovu.",
    },
    publicMode: {
      title: "Ve veřejném režimu jsou běhy vypnuté.",
      action: "Nahrávání běhů funguje jen v aplikaci spuštěné na tvém počítači.",
    },
    invalid: {
      title: "Aplikace nerozuměla odeslaným údajům.",
      action: "Načti stránku znovu (klávesa F5) a zkus to ještě jednou.",
    },
    conflict: {
      title: "Tohle teď udělat nejde.",
      action: "Načti stránku znovu (klávesa F5), ať vidíš aktuální stav.",
    },
    server: {
      title: "V aplikaci se něco pokazilo.",
      action: "Zkus to za chvíli znovu. Když to nepomůže, zavři okno s aplikací a spusť ji znovu.",
    },
    analysis: {
      title: "Rozbor záznamu selhal.",
      action: "Zkus to znovu, nebo pomůže jiný soubor.",
      hints: [
        "Stáhni běh z Garmin Connect znovu (ozubené kolečko, Exportovat originál) a nahraj ho bez rozbalování.",
        "Když to nepomůže, zvol v Garmin Connect místo originálu export do GPX.",
        "Když aplikace nepoznala tvou trasu, vyber ji při nahrávání ze seznamu, nebo zvol Běžel jsem bez plánu.",
      ],
    },
    unknown: {
      title: "Něco se nepovedlo.",
      action: "Zkus to znovu. Když to nepomůže, podívej se do návodu.",
    },
  },
} as const
