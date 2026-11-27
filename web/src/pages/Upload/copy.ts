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
    saveFailed: "Odpověď se nepodařilo uložit.",
    introTitle: "Proč se ptám?",
    introBody:
      "V záznamu jsem našel místa, kde ses zastavil nebo odbočil z trasy. Když mi řekneš proč, " +
      "příště se takovým místům při plánování vyhnu, nebo s nimi budu počítat (třeba s čekáním " +
      "na semaforu). Odpovědi zůstávají jen v téhle aplikaci na tvém počítači. " +
      "Na nic odpovídat nemusíš, otázku můžeš přeskočit.",
    introLimited: (asked: number, found: number) =>
      `Míst, kde ses zastavil nebo odbočil, je ${found}. Zeptám se jen na ${asked} nejdůležitějších, ` +
      "ať neztrácíš čas.",
    mapHint: "Červená značka na mapě je místo, na které se ptám.",
    showWholeRun: "Ukázat celý běh",
    showThisSpot: "Přiblížit na toto místo",
    repeatLabel: "Bude to tam i příště?",
    repeatYes: "Asi ano",
    repeatNo: "Spíš jen tentokrát",
    repeatHelp:
      "Stál tu vlak, byla stavba nebo nějaká akce? Pak zvol „jen tentokrát“. Zapamatuju si to, " +
      "ale počítám s tím jen z malé části.",
    otherTitle: "Co se tam stalo?",
    otherPlaceholder: "Napiš vlastními slovy (nepovinné)",
    otherHelp:
      "Z toho se plánování nic neučí, jen si to uložím k záznamu. Pro učení vyber některou z možností.",
    otherSave: "Uložit",
    otherHelpWithModel:
      "Jazykový model navrhne, jak si to zapamatovat. Nic se nezapamatuje, dokud to nepotvrdíš.",
    thinking: "Čtu poznámku…",
    suggestTitle: "Rozuměl jsem takhle:",
    suggestRemember: "Zapamatovat jako",
    suggestPermanent: "bude tam i příště",
    suggestOccasional: "jen tentokrát",
    suggestYes: "Ano, zapamatovat",
    suggestNo: "Ne, nechat jen poznámku",
    suggestLowTrust:
      "Navrhl to jazykový model a může se mýlit. Poznámka se uloží tak jako tak.",
    otherBack: "Zpět",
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
