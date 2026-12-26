/**
 * The Bot client embeds upstream pages whose copy calls an agent "专家" / "expert".
 * People there only ever meet Bots, so the bundle is reworded once, when it loads.
 */
function rewordZh(text: string): string {
  if (!text.includes("专家")) return text;
  return text
    .replace(/[位名]专家/g, "个专家")
    .replace(/专家(?:\s*Bot)?/g, "Bot")
    .replace(/([\u4e00-\u9fff])Bot/g, "$1 Bot")
    .replace(/Bot([\u4e00-\u9fff])/g, "Bot $1");
}

function rewordEn(text: string): string {
  return text
    .replace(/\bexpert (?=Bots?\b)/gi, "")
    .replace(/\b(a)n expert\b/gi, "$1 Bot")
    .replace(/\bexpert(s?)\b/gi, "Bot$1");
}

/** Reword every string of a locale bundle; ``{{placeholders}}`` keep their names. */
export function botWording<T>(value: T, locale: "zh" | "en"): T {
  if (typeof value === "string")
    return value
      .split(/(\{\{.*?\}\})/)
      .map((part, i) =>
        i % 2 ? part : locale === "zh" ? rewordZh(part) : rewordEn(part),
      )
      .join("") as T;
  if (Array.isArray(value))
    return value.map((item) => botWording(item, locale)) as T;
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [
        key,
        botWording(item, locale),
      ]),
    ) as T;
  return value;
}
