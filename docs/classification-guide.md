# Classification guide for paper entries

This is the contract every person or agent follows when turning a draft in `data/drafts/` into an
atlas entry in `data/papers/`. Read `docs/taxonomy.md` first, then every file in `data/families/`
(the `one_line`, `core_bet` and `branches` define membership) and `data/settings/`.

## 1. Verify (D004)
- **arXiv drafts** already carry metadata fetched from arxiv.org (`data/cache/arxiv.json`). If
  `notes` says `TITLE MISMATCH`, open both the arXiv page and the listed landing page and decide:
  same paper renamed → keep the arXiv title; different paper → correct `arxiv` (search arXiv) or set
  `arxiv: null` and verify via the landing page.
- **Non-arXiv drafts** (`arxiv: null`): fetch the landing page (CVF open access, OpenReview, ACM,
  ACL Anthology, IEEE, PMLR). First search arXiv for the exact title; if an arXiv version exists, set
  `arxiv`, run `.venv/bin/python scripts/fetch_arxiv.py <id>`, and copy title/authors/date/abstract
  from `data/cache/arxiv.json`. Otherwise copy title and full author list from the page, set
  `url`, `status.source` (cvf/openreview/acm/ieee/aclanthology/pmlr/other), `status.verified: true`,
  `status.verified_on: <today>`, and `status.depth: abstract` if you read the abstract on the page
  (`metadata` if not). **Never copy a non-arXiv abstract into `abstract`** — leave it `null`.
- If nothing can be fetched: keep `verified: false`, `depth: metadata`, explain in `notes`.
- Venue: use the venue the paper was accepted at, if stated by the Awesome list, arXiv comments /
  journal_ref, or the landing page. `status` = conference / journal / workshop / preprint.
  Otherwise `name: arXiv YYYY`, `status: preprint`.

## 2. Classify
- `kind` — one of: `method` (proposes a condensation method), `analysis-theory`,
  `evaluation-benchmark`, `trustworthy` (privacy / security / backdoor / robustness / fairness /
  noisy labels), `application` (uses condensation for continual, federated, NAS, medical,
  unlearning, retrieval, …), `survey`, `baseline` (coreset-selection method used as a DD baseline).
  A paper that proposes a new condensation method *for* a trust or application goal is
  `trustworthy`/`application`, but still gets `families` for the mechanism it uses.
- `settings` — what is condensed (`docs/taxonomy.md` Q1). Multimodal-model-as-tool for an image
  classification dataset is `image-classification`, not `vision-language`. Medical image
  classification is `image-classification` with `applications: [medical]`.
- `families` — every family whose core bet the method actually uses, primary first. Typical:
  one mechanism family (P1–P4), plus `parameterization` / `label-distillation` /
  `optimization-recipes` if that is a central contribution. Graph/text/time-series methods get the
  mechanism family too (e.g. GCond → `gradient-matching`). Leave empty only for non-method kinds or
  when no family fits (say why in `notes`).
  - SRe2L-style inversion, RDED-style realistic patch selection and their successors →
    `decoupled-synthesis`.
  - Any method sampling a pretrained diffusion model (fine-tuned or not) → `diffusion-guided-synthesis`.
  - Optimizing GAN/diffusion latents with a matching loss → `generative-latent-optimization`.
  - Storing a generator/model instead of images → `generator-as-dataset`.
  - Improvements to *how* matching is optimized (initialization, model augmentation, curriculum,
    sample weighting, pruning distilled sets, multi-size) → `optimization-recipes` plus the
    matching family they were demonstrated on if one dominates.
- `facets` — fill only what the abstract (or text read) states: `labels`, `prior`, `regime`,
  `parameterization`, `scale` (largest dataset evaluated). Allowed values are in
  `schema/paper.schema.json`. Omit a facet rather than guess.
- `applications` — free strings for application domains: continual-learning, federated-learning,
  nas, medical, privacy, unlearning, retrieval, rl, long-tail, noisy-labels, remote-sensing, …
- `tier` — use the pre-assigned tiers in §4. Everything else: `catalogued`, or `notable` if it is
  published at a major venue (CVPR/ICCV/ECCV/NeurIPS/ICML/ICLR/TPAMI/AAAI) **and** its abstract
  reports a clear, specific advance inside its family.
- `builds_on` — ids of atlas papers the abstract explicitly builds on or names as its baseline
  (e.g. an MTT variant → `mtt-2022`). Only ids that exist in `data/papers/` or `data/drafts/`.

## 3. Write the summary
- 1–3 sentences, the atlas's own words, present tense. Say **what is synthesized or selected, by
  what mechanism, and what the paper reports** — concretely, so a reader could tell it apart from
  its siblings.
- Only claims supported by what you read (`status.depth`). Numbers only if the abstract gives them,
  with dataset and budget ("reports 60.8% on CIFAR-10 at 10 IPC").
- No marketing words (novel, powerful, significantly, state-of-the-art) unless attributed: "reports
  state-of-the-art results on …". No "we". No copying abstract sentences.
- For `analysis-theory` / `evaluation-benchmark` / `survey`: state the finding or scope, not only
  the topic.

## 4. Pre-assigned tiers (DECISIONS D008)
- **landmark:** dd-2018, dc-2021, dsa-2021, kip-2021, mtt-2022, dm-2023, glad-2023, sre2l-2023,
  d4m-2024, mtt-vl-2024, label-worth-2024, gcond-2022
- **core:** frepo-2022, idc-2022, haba-2022, cafe-2022, it-gan-2022, dc-bench-2022, tesla-2023,
  idm-2023, dim-2023, dq-2023, datm-2024, rded-2024, minimax-2024, edc-2024, lors-2024,
  krr-st-2024, video-sdd-2024, avdd-2024, edge-2025, pds-2026, dd-ranking-2025, survey-yu-2023,
  survey-lei-2023, survey-sachdeva-2023, survey-geng-2023, survey-liu-2025
- **notable (at least):** rfad-2022, rcig-2023, ftd-2023, datadam-2023, m3d-2024, ncfm-2025,
  wmdd-2025, fred-2023, rtp-2022, ddif-2025, g-vbsm-2024, cda-2024, dwa-2024, lpld-2024, gift-2025,
  helio-2025, igd-2025, mgd3-2025, d3hr-2025, cao2-2025, vlcp-2025, ld3m-2025, coda-2026,
  repblend-2025, covmatch-2025, mdm-2026, raha-2026, amd-2026, ptm-st-2026, mmdd-2026,
  imagebinddc-2026, what-is-dd-learning-2024, privacy-for-free-2022, no-free-lunch-privacy-2022,
  doorping-2023, sfgc-2023, geom-2024, dilm-2024, rat-bptt-2024, selmatch-2024, pad-2024,
  h-glad-2025, rd3-2026, hard-truths-soft-labels-2026, dd-vs-coresets-2026, the DDM paper
  (arXiv 2412.04748)

## 5. Promote
Write the finished YAML to `data/papers/<id>.yaml` and delete the draft. Remove `awesome_sections`
only if empty. Keep `notes` short or empty. Run `.venv/bin/python scripts/validate.py --quiet` after
every ~10 papers and fix errors you caused. Papers that are off-topic (not about condensing or
distilling a dataset) go to `data/drafts/rejected/<id>.yaml` with a one-line `notes` reason.
