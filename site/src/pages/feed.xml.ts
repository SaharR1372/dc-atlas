// RSS 2.0 feed of the 40 newest papers in the atlas. "Newest" is the day a paper entered the atlas
// when the pipeline records it (data/updates.json → `added_on`, see scripts/build_graph.py), and
// the paper's own first-public date otherwise. Built with the site, so it updates on every deploy.
import type { APIRoute } from "astro";
import { papers, family, shortName, nameIds } from "../lib/atlas";

const esc = (s: string) =>
  String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const plain = (t: string) => String(t ?? "").replace(/\$([^$]*)\$/g, "$1").replace(/\\/g, "");
const when = (p: { added_on?: string | null; date: string }) => p.added_on ?? p.date;
const rfc822 = (d: string) => {
  const [y, m, day] = d.split("-").map(Number);
  return new Date(Date.UTC(y, (m || 1) - 1, day || 1, 12)).toUTCString();
};

export const GET: APIRoute = ({ site }) => {
  const base = `${(site?.toString() ?? "").replace(/\/$/, "")}${import.meta.env.BASE_URL.replace(/\/$/, "")}`;
  const list = papers()
    .slice()
    .sort((a, b) => when(b).localeCompare(when(a)) || b.date.localeCompare(a.date) || a.id.localeCompare(b.id))
    .slice(0, 40);
  const items = list.map((p) => {
    const url = `${base}/papers/${p.id}/`;
    const title = p.short ? `${shortName(p)}: ${plain(p.title)}` : plain(p.title);
    const cats = p.families.map((f) => family(f)?.name).filter(Boolean) as string[];
    return `    <item>
      <title>${esc(`${title} (${p.venue.name})`)}</title>
      <link>${url}</link>
      <guid isPermaLink="true">${url}</guid>
      <pubDate>${rfc822(when(p))}</pubDate>
${cats.map((c) => `      <category>${esc(c)}</category>`).join("\n")}
      <description>${esc(plain(nameIds(String(p.summary ?? "").trim())))}</description>
    </item>`.replace(/\n\n/g, "\n");
  });
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Dataset Condensation Atlas: newest papers</title>
    <link>${base}/</link>
    <atom:link href="${base}/feed.xml" rel="self" type="application/rss+xml" />
    <description>Papers in the Dataset Condensation Atlas, newest first, each checked against its primary source and placed by setting and method family.</description>
    <language>en</language>
    <lastBuildDate>${new Date().toUTCString()}</lastBuildDate>
${items.join("\n")}
  </channel>
</rss>
`;
  return new Response(xml, { headers: { "Content-Type": "application/rss+xml; charset=utf-8" } });
};
