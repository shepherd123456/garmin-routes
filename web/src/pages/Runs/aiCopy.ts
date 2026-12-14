export const RUN_AI_COPY = {
  title: "AI shrnutí běhu",
  intro:
    "Jazykový model porovná běh s plánem a napíše, co se povedlo, co stálo čas a co zkusit " +
    "příště. Posílají se jen čísla a druhy událostí (zastavení, odbočení, zpomalení), " +
    "žádná poloha ani tvoje poznámky.",
  ask: "Shrnout běh",
  again: "Jiný pohled",
  pending: "Model píše shrnutí, obvykle do minuty…",
  wentWell: "Povedlo se",
  nextTime: "Příště",
  writtenBy: (model: string) => `Napsal ${model}`,
} as const
