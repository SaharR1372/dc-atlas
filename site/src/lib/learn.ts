// The visual course ("Learn"): ten short lessons in three parts. The outline below is the whole
// course; a lesson becomes a page when its file exists in content/learn/.
import { getCollection, type CollectionEntry } from "astro:content";

export type Lesson = CollectionEntry<"learn">;
export const LEARN = "/learn";
export const COURSE_TITLE = "Dataset condensation, step by step";

/** While true the course is reachable by its address only: not in the menu, not in search engines. */
export const PREVIEW = false;

export const PARTS = [
  { id: "start", name: "The idea", blurb: "What condensation is, and the first way anyone made it work." },
  { id: "images", name: "Images", blurb: "From ten tiny pictures, one per class, to ImageNet: first by optimizing pixels, then by generating." },
  { id: "image-text", name: "Images with text", blurb: "What changes when the data are image and caption pairs, and how far that has come." },
] as const;

export const OUTLINE: { id: string; part: (typeof PARTS)[number]["id"]; title: string; question: string }[] = [
  { id: "what-is-condensation", part: "start", title: "A dataset small enough to hold", question: "Can a handful of examples stand in for thousands?" },
  { id: "learning-the-data", part: "start", title: "Learning the data instead of the model", question: "How can training examples themselves be learned?" },
  { id: "three-ways-to-match", part: "images", title: "Three ways to match", question: "What can a small set copy from a big one, if not the final accuracy?" },
  { id: "the-imagenet-wall", part: "images", title: "Scaling up to ImageNet", question: "Why did matching stop at small images, and what got past it?" },
  { id: "generating-images", part: "images", title: "Generating instead of optimizing", question: "What does a diffusion model add to condensation?" },
  { id: "reading-results", part: "images", title: "How to read a results table", question: "When is one method's number comparable with another's?" },
  { id: "from-classes-to-pairs", part: "image-text", title: "From classes to pairs", question: "What is left of the problem when there are no classes?" },
  { id: "matching-pairs", part: "image-text", title: "Matching for pairs", question: "How are an image and its caption condensed together?" },
  { id: "generating-pairs", part: "image-text", title: "Generating pairs", question: "Can a diffusion model make the pairs directly?" },
  { id: "what-is-open", part: "image-text", title: "What is still open", question: "Where would new work matter most?" },
];

export async function lessons(): Promise<Lesson[]> {
  return (await getCollection("learn")).sort((a, b) => a.data.order - b.data.order);
}

export const lessonHref = (id: string) => `${LEARN}/${id}`;
export const partOf = (id: string) => PARTS.find((p) => p.id === id)!;

export function minutes(l: Lesson): number {
  const words = (l.body ?? "").replace(/<[^>]+>/g, " ").split(/\s+/).filter(Boolean).length;
  return Math.max(2, Math.round(words / 200) + 1); // one extra minute for the figure
}
