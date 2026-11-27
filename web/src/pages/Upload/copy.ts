export const UPLOAD_COPY = {
  pageTitle: "Nahrát běh",
  subtitle: "Pošli záznam z Garminu a aplikace se z něj poučí.",
  steps: ["Soubor", "Trasa", "Rozbor", "Otázky", "Hotovo"],
  drop: {
    title: "Co jsi dostal z Garminu? Přetáhni sem soubor, ZIP rozbalovat nemusíš.",
    hint: "Vybrat soubor (.zip, .fit, .gz, .gpx, .tcx)",
    inputLabel: "Soubor se záznamem běhu",
    badType: "Tenhle typ souboru neumím. Pošli .zip, .fit, .gz, .gpx nebo .tcx.",
    uploading: "Nahrávám a hledám, kterou trasu jsi běžel…",
    uploadFailed: "Soubor se nepodařilo nahrát.",
    howTitle: "Jak ho získám?",
    howBody:
      "Aplikace Garmin Connect v telefonu soubor neexportuje. Otevři connect.garmin.com " +
      "(v telefonu zapni počítačovou verzi webu), Aktivity, Všechny aktivity, klikni na běh, " +
      "vpravo nahoře ozubené kolečko, Exportovat originál (dostaneš ZIP). Nebo připoj hodinky " +
      "přes USB a zkopíruj soubor ze složky GARMIN/ACTIVITY. U velmi dlouhých běhů volba GPX " +
      "nemusí fungovat, použij originál.",
  },
  proposal: {
    title: "Která trasa to byla?",
    recognised: (title: string, km: string, code: string, percent: number) =>
      `Poznal jsem tuto trasu: ${title} · ${km} · ${code} (shoda ${percent} %)`,
    notRecognised: "Žádnou ze svých tras jsem v záznamu nepoznal.",
    yes: "Ano, to je ona",
    other: "Ne, vybrat jinou",
    noPlan: "Běžel jsem bez plánu",
    pickTitle: "Vyber trasu",
    pickItem: (title: string, code: string, percent: number) =>
      `${title} · ${code} (shoda ${percent} %)`,
    noCandidates: "Zatím nemáš žádné uložené trasy, kterým by se záznam dal přiřadit.",
    confirmFailed: "Trasu se nepodařilo potvrdit.",
    preselected: "Trasu jsem vzal z odkazu, rovnou záznam rozebírám.",
  },
  progress: {
    title: "Rozebírám záznam",
    waiting: "Čekám na začátek rozboru…",
    failed: "Rozbor záznamu selhal.",
    retry: "Zkusit jiný soubor",
  },
  events: {
    title: "Pár otázek k běhu",
    counter: (index: number, total: number) => `Otázka ${index} z ${total}`,
    skip: "Přeskočit",
    occasionally: "Jen občas",
    occasionallyHelp: "Zapni, když to bylo jen tentokrát (stavba, akce, špatné počasí).",
    saveFailed: "Odpověď se nepodařilo uložit.",
  },
  summary: {
    title: "Hotovo, díky!",
    saving: "Ukládám poučení…",
    saveFailed: "Poučení se nepodařilo uložit.",
    noEvents: "V záznamu nebylo nic, na co by se bylo potřeba ptát.",
    answered: (count: number) =>
      count === 1 ? "Zapamatoval jsem si 1 odpověď." : `Zapamatoval jsem si odpovědí: ${count}.`,
    skipped: (count: number) => (count === 0 ? "" : `Přeskočeno: ${count}.`),
    toLearned: "Co se naučilo",
    toRoutes: "Moje trasy",
    toRun: "Podrobnosti běhu",
    another: "Nahrát další běh",
  },
} as const
