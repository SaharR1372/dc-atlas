// Typed accessors over site/src/data/atlas.json, compiled from data/**/*.yaml by
// scripts/build_graph.py (run automatically by `npm run dev` / `npm run build`).
import raw from "../data/atlas.json";
import katex from "katex";

export type Paper = {
  id: string; title: string; short?: string; arxiv?: string | null; url?: string | null; date: string;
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
  problems: Problem[]; papers: Paper[];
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
export const family = (id: string) => F.get(id);
export const setting = (id: string) => S.get(id);
export const problem = (id: string) => PR.get(id);
export const paradigm = (id: string) => PD.get(id);

export const MATRIX_PARADIGMS = ["selection", "bilevel", "surrogate-matching", "decoupled", "generative"];

export const familiesIn = (paradigmId: string) => A.families.filter((f) => f.paradigm === paradigmId);
export const papersInFamily = (fid: string) => A.papers.filter((p) => p.families.includes(fid));
export const papersInSetting = (sid: string) => A.papers.filter((p) => p.settings.includes(sid));
export const paradigmsOf = (p: Paper) => [...new Set(p.families.map((f) => F.get(f)?.paradigm).filter(Boolean) as string[])];
export const papersCiting = (pid: string) => A.papers.filter((p) => (p.builds_on ?? []).includes(pid));

export function matrixCell(settingId: string, paradigmId: string): Paper[] {
  return A.papers.filter((p) => p.settings.includes(settingId) && paradigmsOf(p).includes(paradigmId));
}

export const label = (p?: Paper) => (p ? p.short ?? p.title : "");
/** Short name plus its disambiguation when two papers share one ("PRISM (video)"). */
export const shortName = (p: Paper) =>
  p.short ? (p.short_disambiguation ? `${p.short} (${p.short_disambiguation})` : p.short) : p.title;
export const year = (p: Paper) => p.date.slice(0, 4);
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
  trustworthy: "Trustworthy DD", application: "Application", survey: "Survey", baseline: "Selection baseline",
};
export const ROLE_LABEL: Record<string, string> = {
  precursor: "Before", origin: "Origin", evidence: "Evidence", improvement: "Improvement",
  scaling: "Scaling up", extension: "Extension", challenge: "Challenge",
};
export const ROLE_ORDER = ["precursor", "origin", "evidence", "improvement", "scaling", "extension", "challenge"];
export const TIER_ORDER = ["landmark", "core", "notable", "catalogued"];
export const VENUE_TIER_LABEL: Record<string, string> = {
  A: "Tier A: one of the field's main venues", B: "Tier B: a strong venue of a neighbouring community",
  C: "Tier C: preprint, workshop or other venue",
};
/** The base path ("/dc-atlas/") for URLs built in client-side code, which base-href.mjs cannot rewrite. */
export const BASE = import.meta.env.BASE_URL.replace(/\/?$/, "/");
export const DEPTH_LABEL: Record<string, string> = {
  metadata: "metadata verified", abstract: "abstract read", "full-text": "full text read",
};
