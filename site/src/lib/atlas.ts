// Typed accessors over site/src/data/atlas.json, compiled from data/**/*.yaml by
// scripts/build_graph.py (run automatically by `npm run dev` / `npm run build`).
import raw from "../data/atlas.json";
import katex from "katex";

export type Paper = {
  id: string; title: string; title_tex?: string; short?: string; arxiv?: string | null; url?: string | null; date: string;
  venue: { name: string; status: string }; authors: string[]; kind: string; settings: string[];
  families: string[]; facets?: Record<string, any>; applications?: string[]; tier: string;
  links?: Record<string, string | null>; status: { verified: boolean; verified_on?: string | null; source?: string; depth: string };
  summary: string; abstract?: string | null; explained?: Record<string, string>; builds_on?: string[];
  notes?: string;
  short_disambiguation?: string; venue_tier?: "A" | "B" | "C"; admitted_because?: string; studies?: string[];
  citations?: number | null; added_on?: string | null; affiliations?: string[];
};
export type Family = {
  id: string; name: string; paradigm: string; order: number; one_line: string; core_bet: string;
  formulation?: string; formulation_note?: string; since: number; status: string;
  branches?: { id: string; name: string; description: string; papers?: string[] }[];
  arc?: { paper: string; role: string; note: string }[]; strengths?: string[]; weaknesses?: string[];
  competes_with?: string[]; open_problems?: string[]; explanation?: string | null;
};
export type Setting = {
  id: string; name: string; short?: string; group?: string; order: number; one_line: string; sample: string;
  evaluation: string; budget_unit: string; benchmarks?: string[]; what_is_different?: string[];
  pitfalls?: string[]; key_papers?: string[]; explanation?: string | null;
};
export type Paradigm = { id: string; code: string; name: string; question: string; one_line: string; coupling: string };
export type Problem = {
  id: string; statement: string; why: string; status: string; settings?: string[];
  evidence?: { paper: string; note: string }[]; attacked_by?: string[];
};

const A = raw as unknown as {
  stats: Record<string, any>; paradigms: Paradigm[]; settings: Setting[]; families: Family[];
  problems: Problem[]; papers: Paper[]; names: Record<string, string>;
};

export const stats = () => A.stats;
export const paradigms = () => A.paradigms;
export const settings = () => A.settings;
export const families = () => A.families;
export const problems = () => A.problems;
export const papers = () => A.papers;

const byId = <T extends { id: string }>(xs: T[]) => new Map(xs.map((x) => [x.id, x]));
const P = byId(A.papers), F = byId(A.families), S = byId(A.settings), PR = byId(A.problems), PD = byId(A.paradigms);
export const paper = (id: string) => P.get(id);

// Prose (summaries, explanations) names other papers by atlas id, e.g. "dd-2018". Show each as its
// name: a link when the paper has a page, plain text otherwise. Returns HTML (input is escaped).
const escHtml = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const ID_RE = /\b([a-z0-9]+(?:-[a-z0-9]+)*-(?:19|20)\d{2}(?:-\d)?)\b/g;
const linkText = (s: string) =>
  escHtml(s).replace(ID_RE, (m) => {
    const q = P.get(m);
    if (q) return `<a href="/papers/${q.id}" title="${escHtml(q.title)}">${escHtml(q.short ?? q.title)}</a>`;
    return A.names[m] ? escHtml(A.names[m]) : m;
  });
// Inline math written as $...$ is rendered with KaTeX; a span that fails to parse stays as text.
const MATH_RE = /\$([^$\n]+?)\$/g;
/** Typed "--" and "+/-" become a dash and a plus-minus sign; math and verbatim abstracts are left alone. */
const typography = (s: string) => s.replace(/\s--\s/g, " — ").replace(/\s?\+\/-\s?/g, " ± ");
export const linkIds = (s: string) => withMath(s, (x) => linkText(typography(x)));
/** Text with $...$ math rendered and everything else escaped (verbatim abstracts: no id linking). */
export const mathText = (s: string) => withMath(plainMacros(s), latexText);
// Authors' own macros left in arXiv abstracts, shown as the name they stand for.
const plainMacros = (s: string) => s
  .replace(/\$\\href\{([^{}]*)\}\{\\text\{[^{}]*\}\}\$/g, "$1")
  .replace(/\\href\{([^{}]*)\}\{\1\}/g, "$1")
  .replace(/\\algopt\b/g, "ReLA").replace(/\\libn?\b/g, "DP-GENG").replace(/\\mymethod(\{\})?/g, "NCFM")
  .replace(/\\textasciitilde/g, "\u223C").replace(/``([^`']+)''/g, "\u201C$1\u201D");
// Text-mode LaTeX found in arXiv abstracts (\textbf{..}, \emph{..}, \url{..}) as HTML; applied
// innermost-first so nested commands work. An unknown one-argument macro keeps its argument.
const TEXT_CMDS: [RegExp, string][] = [
  [/\\(?:textbf|mathbf|bf)\{([^{}]*)\}/g, "<strong>$1</strong>"],
  [/\\(?:emph|textit|it)\{([^{}]*)\}/g, "<em>$1</em>"],
  [/\\texttt\{([^{}]*)\}/g, "<code>$1</code>"],
  [/\\textsuperscript\{([^{}]*)\}/g, "<sup>$1</sup>"],
  [/\\(?:url|href)\{([^{}]*)\}(?:\{([^{}]*)\})?/g, "$1"],
  [/\\[a-zA-Z]+\{([^{}]+)\}/g, "$1"],
];
function latexText(x: string) {
  let s = escHtml(x), prev = "";
  while (s !== prev) { prev = s; for (const [re, to] of TEXT_CMDS) s = s.replace(re, to); }
  return s.replace(/~/g, "&nbsp;").replace(/\\%/g, "%");
}
function withMath(s: string, text: (x: string) => string) {
  let out = "", last = 0;
  for (const m of s.matchAll(MATH_RE)) {
    let math: string | null = null;
    try { math = katex.renderToString(m[1], { throwOnError: true, output: "html" }); } catch { math = null; }
    if (math === null) continue;
    out += text(s.slice(last, m.index)) + math;
    last = m.index! + m[0].length;
  }
  return out + text(s.slice(last));
}
/** The same, as plain text (feeds, meta descriptions). */
export const nameIds = (s: string) => s.replace(ID_RE, (m) => (P.get(m)?.short ?? P.get(m)?.title ?? A.names[m] ?? m));
export const family = (id: string) => F.get(id);
export const setting = (id: string) => S.get(id);
export const problem = (id: string) => PR.get(id);
export const paradigm = (id: string) => PD.get(id);

export const MATRIX_PARADIGMS = ["selection", "bilevel", "surrogate-matching", "decoupled", "generative"];

export const familiesIn = (paradigmId: string) => A.families.filter((f) => f.paradigm === paradigmId);
export const papersInFamily = (fid: string) => A.papers.filter((p) => p.families.includes(fid));
export const papersInSetting = (sid: string) => A.papers.filter((p) => p.settings.includes(sid));
export const paradigmsOf = (p: Paper) => [...new Set(p.families.map((f) => F.get(f)?.paradigm).filter(Boolean) as string[])];
/**
 * The paradigm rows a paper is shown in (sky map, explorer filter): the paradigms of its families,
 * or the "understanding & trust" lens when it has no family. Not used by matrixCell, which has no lens row.
 */
export const LENS = "lens";
export const rowsOf = (p: Paper) => {
  const ps = paradigmsOf(p);
  return ps.length ? ps : [LENS];
};
export const papersCiting = (pid: string) => A.papers.filter((p) => (p.builds_on ?? []).includes(pid));

export function matrixCell(settingId: string, paradigmId: string): Paper[] {
  return A.papers.filter((p) => p.settings.includes(settingId) && paradigmsOf(p).includes(paradigmId));
}

export const label = (p?: Paper) => (p ? p.short ?? p.title : "");
/** Short name plus its disambiguation when two papers share one ("PRISM (video)"). */
export const shortName = (p: Paper) =>
  p.short ? (p.short_disambiguation ? `${p.short} (${p.short_disambiguation})` : p.short) : p.title;
export const year = (p: Paper) => p.date.slice(0, 4);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** A date at the precision the data has: "2025", "March 2025" or "2025-03-14". */
export const dateLabel = (d: string) => {
  const [y, m, day] = d.split("-");
  if (!m) return y;
  if (!day) return `${MONTHS[Number(m) - 1] ?? m} ${y}`;
  return d;
};
/** The title without a leading "SHORT:" when the short name already precedes it. */
export const titleAfterShort = (p: Paper) => {
  if (!p.short) return p.title;
  const esc = p.short.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const rest = p.title.replace(new RegExp(`^${esc}\\s*:\\s*`), "");
  return rest && rest !== p.title ? rest : p.title;
};
/** Cut text at a word boundary for meta descriptions. */
export const truncate = (s: string, n = 155) => {
  const t = s.replace(/\s+/g, " ").trim();
  if (t.length <= n) return t;
  const cut = t.slice(0, n - 1);
  const sp = cut.lastIndexOf(" ");
  return `${(sp > n * 0.6 ? cut.slice(0, sp) : cut).replace(/[\s,;:.–—-]+$/, "")}…`;
};
export const paperHref = (p: Paper | string) => `/papers/${typeof p === "string" ? p : p.id}`;
export const primaryUrl = (p: Paper) => (p.arxiv ? `https://arxiv.org/abs/${p.arxiv}` : p.url ?? p.links?.openreview ?? null);
export const authorsShort = (p: Paper) =>
  p.authors.length <= 3 ? p.authors.join(", ") : `${p.authors.slice(0, 3).join(", ")} et al.`;

export const paradigmColor = (id?: string) => (id ? `var(--p-${id})` : "var(--border-strong)");

export function tex(src: string, display = true): string {
  return katex.renderToString(src, { displayMode: display, throwOnError: false, strict: "ignore" });
}

export const KIND_LABEL: Record<string, string> = {
  method: "Method", "analysis-theory": "Analysis & theory", "evaluation-benchmark": "Evaluation & benchmark",
  trustworthy: "Privacy, robustness and fairness", application: "Application", survey: "Survey", baseline: "Selection baseline",
};
/** Readable names for design-choice facet values (schema/paper.schema.json `facets`). */
export const FACET_VALUE_LABEL: Record<string, Record<string, string>> = {
  parameterization: {
    pixels: "Pixels", "downsampled-multiformation": "Down-sampled / multi-formation images",
    "factorized-bases": "Factorized bases", "addressable-memory": "Addressable memory",
    frequency: "Frequency coefficients", "sparse-dictionary": "Sparse dictionary codes", "neural-field": "Neural field",
    gaussian: "Gaussians", "color-quantized": "Color-quantized images", "generative-latent": "Generative latents",
    "generator-weights": "Generator weights", "embedding-features": "Embeddings / features",
    "similarity-matrix": "Similarity matrix", "graph-structure": "Graph structure", other: "Other",
  },
  labels: {
    hard: "Hard labels", learned: "Learned labels", "soft-static": "Soft labels, fixed",
    "soft-relabel": "Soft labels, relabeled per crop", "similarity-matrix": "Similarity matrix",
    none: "None", mixed: "Mixed",
  },
  prior: {
    none: "None", "random-networks": "Randomly initialized networks", "trained-experts": "Trained expert networks",
    "pretrained-classifier": "Pre-trained classifier", gan: "GAN", vae: "VAE", diffusion: "Diffusion model",
    "text-to-image-diffusion": "Text-to-image diffusion model", autoregressive: "Autoregressive generator",
    flow: "Flow-matching generator", "vision-language-model": "Vision–language model", llm: "Large language model",
    "ntk-kernel": "NTK kernel",
  },
  regime: {
    bilevel: "Bi-level", "single-level": "Single-level surrogate", decoupled: "Decoupled (frozen teacher)",
    "training-free": "Training-free (no network is trained)", "generator-fine-tuning": "Generator training / fine-tuning",
    selection: "Selection of real data",
  },
  scale: {
    "mnist-cifar": "MNIST / CIFAR", "tiny-imagenet": "Tiny ImageNet", "imagenet-subsets": "ImageNet subsets",
    "imagenet-1k": "ImageNet-1K", "imagenet-21k": "ImageNet-21K", "flickr30k-coco": "Flickr30K / COCO",
    "large-scale-other": "Other large-scale data",
  },
};
export const facetValue = (k: string, v: string) => FACET_VALUE_LABEL[k]?.[v] ?? v;
export const ROLE_LABEL: Record<string, string> = {
  precursor: "Before", origin: "Origin", evidence: "Evidence", improvement: "Improvement",
  scaling: "Scaling up", extension: "Extension", challenge: "Challenge",
};
export const ROLE_ORDER = ["precursor", "origin", "evidence", "improvement", "scaling", "extension", "challenge"];
export const TIER_ORDER = ["landmark", "core", "notable", "catalogued"];
/** What each tier means, shown as a tooltip wherever a tier badge appears. */
export const TIER_NOTE: Record<string, string> = {
  landmark: "Started a family or changed its direction",
  core: "Needed to understand a family today",
  notable: "A meaningful step inside a family",
  catalogued: "Checked and classified, not discussed in the text",
};
export const VENUE_TIER_LABEL: Record<string, string> = {
  A: "Tier A: one of the field's main venues", B: "Tier B: a strong venue of a neighboring community",
  C: "Tier C: preprint, workshop or other venue",
};
/** The base path ("/dc-atlas/") for URLs built in client-side code, which base-href.mjs cannot rewrite. */
export const BASE = import.meta.env.BASE_URL.replace(/\/?$/, "/");
export const DEPTH_LABEL: Record<string, string> = {
  metadata: "metadata verified", abstract: "abstract read", "main-results": "main results read", "full-text": "full text read",
};
