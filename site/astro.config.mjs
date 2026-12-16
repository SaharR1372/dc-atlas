import { defineConfig } from "astro/config";
import mdx from "@astrojs/mdx";
import sitemap from "@astrojs/sitemap";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import baseHref from "./base-href.mjs";
import { existsSync, readFileSync } from "node:fs";

// Renamed paper ids (data/redirects.yaml, compiled by scripts/build_graph.py) keep their old URLs.
const redirectsFile = new URL("./src/data/redirects.json", import.meta.url);
const base = process.env.SITE_BASE ?? "/dc-atlas";
const prefix = base === "/" ? "" : base.replace(/\/$/, "");
// Astro does not add `base` to redirect targets, so the targets carry it here.
const redirects = Object.fromEntries(
  Object.entries(existsSync(redirectsFile) ? JSON.parse(readFileSync(redirectsFile, "utf8")) : {})
    .map(([from, to]) => [from, to.startsWith(prefix + "/") ? to : prefix + to]));

// Published as a GitHub Pages project site (DECISIONS D009), which serves from a sub-path.
// Source files write root-absolute links; `baseHref` prefixes them in the emitted HTML.
// For a custom domain set SITE_URL to the domain and SITE_BASE to "/".
export default defineConfig({
  site: process.env.SITE_URL ?? "https://saharr1372.github.io",
  base,
  trailingSlash: "ignore",
  redirects,
  markdown: {
    remarkPlugins: [remarkMath],
    rehypePlugins: [rehypeKatex],
  },
  integrations: [mdx(), sitemap(), baseHref()],
});
