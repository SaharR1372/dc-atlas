// Long evidence paragraphs: show the opening sentences, fold the rest under "More numbers".
const ABBR = /(?:\b(?:vs|e\.g|i\.e|et al|Fig|Figs|Tab|Eq|Eqs|Sec|approx|cf|resp|No)\.|\b[A-Z]\.|\d\.)$/;
export function splitLead(text: string, words = 45): [string, string] {
  if (text.split(/\s+/).length <= words + 30) return [text, ""];
  const parts = text.split(/(?<=\.)\s+(?=[A-Z(\[$])/);
  let lead = "", i = 0;
  while (i < parts.length) {
    lead += (lead ? " " : "") + parts[i]; i++;
    if (ABBR.test(parts[i - 1])) continue;
    if (lead.split(/\s+/).length >= 18) break;
  }
  const rest = parts.slice(i).join(" ");
  return rest.split(/\s+/).length < 25 ? [text, ""] : [lead, rest];
}
