// Garmin Connect menu names change from time to time; when they do, fix them here only.
export const GARMIN_CONNECT_URL = "https://connect.garmin.com"

export const GUIDE_COPY = {
  pageTitle: "Jak to celé funguje",
  subtitle:
    "Od vygenerované trasy přes běh až po to, jak se aplikace z tvého běhu poučí. " +
    "Nic technického znát nemusíš.",
  overview: {
    title: "Celý postup ve 4 krocích",
  },
  fromWatch: {
    title: "Jak dostanu běh z hodinek do aplikace",
    steps: [
      {
        text: "Po doběhu nech hodinky nahrát běh do telefonu.",
        hint: "Aplikace Garmin Connect se musí otevřít a synchronizovat. Běh se objeví v seznamu Aktivit.",
      },
      {
        text: "Na počítači otevři stránku connect.garmin.com a přihlas se.",
        hint: "Stejným účtem, jaký máš v telefonu.",
      },
      {
        text: "V nabídce vlevo zvol Aktivity, pak Všechny aktivity a klikni na název svého běhu.",
        hint: "Klikni na název, ne na zaškrtávací políčko.",
      },
      {
        text: "Vpravo nahoře klikni na ozubené kolečko a zvol Exportovat originál.",
        hint: "Do počítače se stáhne soubor ZIP, nejčastěji do složky Stažené soubory.",
      },
      {
        text: "Soubor nerozbaluj. Vrať se do aplikace a otevři Nahrát běh.",
        hint: "Soubor přetáhni do rámečku, nebo na rámeček klikni a soubor vyber.",
      },
    ],
    openGarmin: "Otevřít Garmin Connect",
    openGarminHint: "Otevře se v novém okně prohlížeče.",
  },
  phoneOnly: {
    title: "Mám to jen v telefonu",
    paragraphs: [
      "Aplikace Garmin Connect v telefonu soubor se záznamem exportovat neumí. Tahle aplikace " +
        "běží na tvém počítači, takže export nejlépe udělej rovnou na počítači.",
      "Když jsi jen u telefonu: otevři v prohlížeči telefonu connect.garmin.com a zapni verzi " +
        "pro počítač (Chrome: tři tečky, Verze pro počítač; Safari: tlačítko aA, Požádat " +
        "o web pro počítače). Postupuj stejně jako výš a stažený soubor si pošli do počítače " +
        "(e-mailem sobě, přes cloudové úložiště nebo kabelem).",
    ],
  },
  usb: {
    title: "Starší hodinky: přes USB kabel",
    body:
      "Připoj hodinky kabelem. V Průzkumníku se může objevit disk GARMIN. Otevři ho, složku " +
      "Activity (název se může lišit podle modelu) a zkopíruj soubor s nejnovějším datem " +
      "a příponou .fit. Novější modely se jako disk často neukážou, pak použij postup přes " +
      "Garmin Connect.",
  },
  faq: {
    title: "Co když…",
    items: [
      {
        question: "Nevidím ozubené kolečko",
        answer:
          "Nejspíš jsi na seznamu aktivit. Klikni na název běhu, otevře se jeho stránka " +
          "a ozubené kolečko je vpravo nahoře.",
      },
      {
        question: "Chybí volba Exportovat originál",
        answer:
          "U běhu nahraného z jiné aplikace originál není. Zvol export do GPX (GPX je soubor " +
          "s trasou, který hodinky umí otevřít). U velmi dlouhých běhů ale export do GPX " +
          "nemusí jít.",
      },
      {
        question: "Stáhl se zabalený soubor, mám ho rozbalit?",
        answer:
          "Ne. Stáhne se soubor ZIP, to je zabalený soubor. Aplikace si ho rozbalí sama, " +
          "nahraj ho tak, jak je.",
      },
      {
        question: "Aplikace píše, že v souboru nic nenašla",
        answer: "Stáhni běh z Garmin Connect znovu. Když to nepomůže, zkus export do GPX.",
      },
      {
        question: "Aplikace nepoznala moji trasu",
        answer: "Vyber ji ze seznamu, nebo zvol Běžel jsem bez plánu.",
      },
      {
        question: "Rozbor trvá dlouho",
        answer:
          "Po aktualizaci aplikace se mapy jednorázově doplňují, trvá to asi 20 minut. " +
          "Potom je to rychlé.",
      },
      {
        question: "Soubor je moc velký",
        answer: "Aplikace přijme soubor nejvýš do 20 MB. Zkus místo originálu export do GPX.",
      },
      {
        question: "Kam se moje data posílají?",
        answer:
          "Záznamy běhů zůstávají jen v tomto počítači. Když je zapnuté hodnocení jazykovým " +
          "modelem, dostane jen čísla o běhu (délku, čas, zastávky), nikdy polohu ani názvy míst.",
      },
    ],
  },
  toUpload: "Nahrát běh",
  toGenerate: "Vygenerovat trasu",
  dialog: {
    open: "Jak ho získám? Návod krok za krokem",
    title: "Jak dostanu běh z hodinek do aplikace",
    fullGuide: "Celý návod",
    close: "Zavřít",
  },
} as const
