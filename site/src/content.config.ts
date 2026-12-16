import { defineCollection, z } from "astro:content";
import { glob } from "astro/loaders";

// Long-form MDX lives at the repo root under content/ (DECISIONS D003); the glob loader's base is
// resolved relative to the Astro project root (site/). File name = entity id.
const mdx = z.object({ title: z.string().optional() });

const families = defineCollection({ loader: glob({ pattern: "**/*.mdx", base: "../content/families" }), schema: mdx });
const settings = defineCollection({ loader: glob({ pattern: "**/*.mdx", base: "../content/settings" }), schema: mdx });
const pages = defineCollection({ loader: glob({ pattern: "**/*.mdx", base: "../content/pages" }), schema: mdx });

export const collections = { families, settings, pages };
