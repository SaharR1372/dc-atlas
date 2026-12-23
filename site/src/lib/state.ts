// The synthesis essay ("State of the field"): chapters in content/state/*.mdx, read in `order`.
import { getCollection, type CollectionEntry } from "astro:content";
import { paper, label } from "./atlas";

export type Chapter = CollectionEntry<"state">;
export const ESSAY = "/state-of-the-field";
export const ESSAY_TITLE = "Where dataset condensation stands";

const TIER_RANK: Record<string, number> = { landmark: 0, core: 1, notable: 2, catalogued: 3 };

export async function chapters(): Promise<Chapter[]> {
  return (await getCollection("state")).sort((a, b) => a.data.order - b.data.order);
}

export const chapterHref = (c: Chapter | string) => `${ESSAY}/${typeof c === "string" ? c : c.id}`;

/** Words and reading time of a chapter's text (links and markup stripped). */
export function readingMinutes(c: Chapter): number {
  const text = (c.body ?? "").replace(/\]\([^)]*\)/g, "]").replace(/[#*|>\-_`[\]]/g, " ");
  const words = text.split(/\s+/).filter(Boolean).length;
  return Math.max(1, Math.round(words / 220));
}

/** The papers a chapter cites, most important first (tier, then first mention). */
export function citedPapers(c: Chapter, n = 4) {
  const ids = [...new Set([...(c.body ?? "").matchAll(/\/papers\/([a-z0-9-]+)/g)].map((m) => m[1]))];
  return ids
    .map((id, i) => ({ p: paper(id), i }))
    .filter((x) => x.p && x.p.kind !== "survey")
    .sort((a, b) => (TIER_RANK[a.p!.tier] ?? 9) - (TIER_RANK[b.p!.tier] ?? 9) || a.i - b.i)
    .slice(0, n)
    .map((x) => ({ id: x.p!.id, label: label(x.p) }));
}

/** Old single-page anchors (before the essay was split into chapters) -> new chapter URLs. */
export const OLD_ANCHORS: Record<string, string> = {
  "1-how-to-think-about-the-field": "images-to-imagenet#four-questions-five-paradigms",
  "2-unimodal-condensation": "images-to-imagenet",
  "21-the-small-scale-era-fidelity-versus-cost-20182023": "images-to-imagenet#the-small-scale-era-fidelity-versus-cost",
  "22-the-scale-break-two-answers-to-imagenet-1k-2023": "images-to-imagenet#2023-methods-reach-imagenet",
  "23-decoupled-synthesis-more-teacher-signal-or-more-realism-20242026": "teachers-and-generators#decoupled-synthesis-more-teacher-signal-or-more-realism",
  "24-generative-priors-from-searching-latents-to-choosing-samples-20222026": "teachers-and-generators#generative-priors-from-searching-latents-to-choosing-samples",
  "25-the-reckoning-what-the-numbers-were-measuring-20242026": "the-reckoning#four-lines-of-evidence",
  "26-where-unimodal-condensation-ended-up": "the-reckoning#where-unimodal-condensation-ended-up",
  "3-multimodal-condensation-a-different-problem": "multimodal",
  "31-what-changes": "multimodal#what-changes",
  "32-four-bets": "multimodal#four-approaches",
  "33-why-the-numbers-cannot-be-pooled": "multimodal#why-the-numbers-cannot-be-pooled",
  "34-where-multimodal-condensation-ended-up": "multimodal#where-multimodal-condensation-ended-up",
  "4-beyond-images": "beyond-images",
  "5-cross-cutting-lessons": "lessons-and-open-bets#cross-cutting-lessons",
  "6-open-bets-for-20262027": "lessons-and-open-bets#open-questions-for-20262027",
};
