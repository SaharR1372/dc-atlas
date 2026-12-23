# Taxonomy of dataset condensation — design rationale

Status: v1.1, 2026-12-15.

## The problem with existing organizations

Every existing organization of the field mixes kinds of thing on one level:

- The four 2023 surveys organize by **optimization objective** (performance matching / parameter
  matching / distribution matching), which predates the three things that reshaped the field
  since: decoupled ImageNet-scale synthesis (SRe2L, 2023), soft-label relabeling as the dominant
  source of accuracy (2024), and diffusion-based generative distillation (2024–2026).
- The Awesome-Dataset-Distillation list puts objectives ("Gradient/Trajectory Matching"),
  representations ("Parametrization"), label handling ("Label Distillation"), data types
  ("Multimodal", "Video", "Graph") and meta-work ("Better Understanding", "Benchmark") side by side
  as siblings. A paper that does trajectory matching on image–text pairs with a factorized
  representation has to be put under one of three headings, and the other two facts are lost.
- A user-level intuition — "unimodal has simple and generative methods; multimodal has …" — is
  correct in spirit but conflates *what data is distilled* with *how it is distilled*.

## The atlas answers four independent questions

Every entry in the atlas is placed by answering four questions separately. Each is a filterable
facet; none is forced into another.

### Q1. Setting — *what is being condensed, for which learner?*

| id | setting | what "a sample" is | typical evaluation |
|---|---|---|---|
| `image-classification` | Unimodal image classification | image + class label | train a fresh ConvNet/ResNet on S, top-1 on the real test set; images-per-class (IPC) budget |
| `vision-language` | Paired image–text | image + caption(s) | train/fine-tune a dual encoder on S, image↔text retrieval recall on Flickr30K / COCO; budget = number of pairs |
| `audio-visual-omni` | Audio–visual and omnimodal | clip + audio (+ text) | audio-visual classification / retrieval |
| `video` | Video | clip + label | action recognition |
| `graph` | Graphs | node features + adjacency | node / graph classification with a GNN |
| `text` | Text and language models | token sequence | text classification, LM fine-tuning |
| `time-series` | Time series and spatio-temporal | sequence | forecasting / classification |
| `self-supervised` | Pre-training and transfer | unlabeled image | linear probe / fine-tune transfer of a model pre-trained on S |
| `dense-prediction` | Detection, segmentation, low-level | image + dense target | mAP / mIoU / PSNR |
| `generative-model-training` | Training data for generative models | real image + class, for a generator | train a diffusion/flow transformer on S, FID at matched steps |
| `other-data` | 3D, tabular, recommendation, speech, EEG, RL, … | domain-specific | domain-specific |

**Two meanings of "multimodal" are kept apart.** (a) The *distilled dataset itself* is
multimodal — `setting: vision-language`. (b) A multimodal *model* is used as a tool to distill a
unimodal dataset (a text-to-image diffusion prior, CLIP/VLM text prototypes) —
`setting: image-classification`, `prior: vision-language`. Mixing them is the most common
categorization error in 2025–2026 related-work sections.

### Q2. Paradigm and family — *how is the synthetic set obtained?*

Five paradigms, ordered by how far the synthetic set is from the real data and how much of the
learner is in the loop. Families are the unit the atlas narrates.

**P0 — Selection (reference point).** S ⊂ T.
- `coreset-selection` — herding, k-center, forgetting, EL2N/GraNd. Kept because every DD table
  uses them as baselines and because recent critiques ask whether distilled sets beat them.
- `dataset-quantization` — select bins of real data, compress, and drop patches.

**P1 — Bi-level performance matching.** Optimize S so that a model trained on S performs well on
T, differentiating through (or solving in closed form) the inner training.
- `meta-learning-bptt` — unrolled inner loop (DD 2018, RaT-BPTT).
- `kernel-closed-form` — replace inner training with kernel ridge regression / NTK / random
  features (KIP, RFAD, FRePo, RCIG).

**P2 — Surrogate matching with a network in the loop.** Replace the bi-level objective with
a single-level proxy computed through networks.
- `gradient-matching` — match per-step gradients (DC, DSA, DCC, LCMat).
- `trajectory-matching` — match multi-step parameter trajectories of experts (MTT, FTD, TESLA,
  DATM, PAD, SelMatch, ATT).
- `distribution-matching` — match feature distributions of randomly initialized or lightly
  trained networks (DM, CAFE, IDM, DataDAM, M3D, DDM, NCFM, WMDD).

**P3 — Decoupled, teacher-driven synthesis.** Train one teacher on T once; synthesize S from
the teacher alone (no bi-level coupling); then train students with the teacher's soft labels.
The paradigm that made ImageNet-1K and ImageNet-21K tractable.
- `decoupled-synthesis` — branches: *inversion* (BN-statistics matching: SRe2L, CDA, G-VBSM,
  EDC, DWA, DELT, CV-DD, FADRM) and *realistic selection* (crop/score/stitch real patches:
  RDED and successors).

**P4 — Generative priors.** Use a pretrained generative model as the space, the artifact, or
the sampler of S.
- `generative-latent-optimization` — optimize latent codes of a GAN / diffusion / VAE with a
  P2 objective (IT-GAN, GLaD, H-GLaD, LD3M, latent-space DD).
- `generator-as-dataset` — the distilled artifact is a (small) generator or model (DiM, D2M,
  MGDD).
- `diffusion-guided-synthesis` — sample S from a (possibly fine-tuned) diffusion model, steering
  for representativeness and diversity: prototypes/modes (D4M, MGD3, PDS), fine-tuning (Minimax,
  EDGE), guidance (IGD, learnability-, manifold-, set-coupled guidance), inversion/latent
  statistics (D3HR), VL-conditioned (VLCP, EVLF, CoDA).
- `autoregressive-flow-synthesis` — the same idea with VAR or flow-matching generators (HIERAMP,
  ProtoVAR, path-guided flow matching).

### The `regime` facet

`facets.regime` records how a method's synthesis is optimized, with one meaning per value, so that
it follows the paradigm of the family rather than each paper's own vocabulary:

| value | meaning | families |
|---|---|---|
| `bilevel` | the objective is performance after the full inner training, obtained by differentiating through it, by implicit or first-order hypergradients, by zeroth-order (evolutionary) search, or in closed form | meta-learning (BPTT), kernel / closed-form |
| `single-level` | a surrogate loss computed through a network or a short segment of its training (gradients, trajectory segments, features), or directly on data statistics (e.g. graph spectra) | gradient, trajectory and distribution matching; latent optimization |
| `decoupled` | a frozen teacher drives synthesis; no student in the loop | decoupled synthesis |
| `training-free` | no network is trained: sampling, selection in a generator's output space, a closed-form statistic, or a short refinement of each sample against fixed pretrained models (CaO₂) | diffusion / autoregressive / flow sampling; some distribution matching |
| `generator-fine-tuning` | a generator is trained or fine-tuned, and the generator (or its samples) is the artifact | generator-as-dataset; fine-tuned diffusion |
| `selection` | real samples or patches are selected or quantized | coreset selection, dataset quantization, realistic decoupled selection |

Trajectory matching unrolls a few student steps, but it matches a segment of an expert's training
rather than final performance, so it is `single-level` by this definition (paradigm P2). The allowed
values per family are listed in `data/families/*.yaml` (`regimes`) and checked by the validator.

### Q3. Orthogonal design choices — *what is stored, and how is it trained?*

These attach to a method in any paradigm; they are facets, not siblings of the families above.

- `parameterization` — *what is stored*: pixels, down-sampled/multi-formation (IDC), bases +
  hallucinators (HaBa), addressable memories, frequency coefficients (FreD), sparse codes
  (SPEED), neural fields (DDiF), Gaussians, color palettes, generative latents.
- `label-distillation` — *what the label is*: hard, learned, soft teacher labels, relabeling at
  every epoch, label-space compression. Since 2024 this is the largest single confound in
  reported accuracy.
- `optimization-recipes` — model augmentation, curriculum, sample weighting, multi-size / slimmable
  sets, pruning of distilled sets, initialization.

### Q4. Lens — *what kind of contribution is it?*

`method` · `analysis-theory` · `evaluation-benchmark` · `trustworthy` (privacy, security,
robustness, fairness) · `application` (continual, federated, NAS, medical, unlearning, RL, …) ·
`survey`.

## Why this shape

1. **It separates choices that vary independently.** Trajectory matching has been applied to
   images, image–text pairs, graphs and medical scans; parameterizations have been combined with
   gradient, trajectory and distribution matching; soft labels are used by nearly every P3/P4
   method. A tree cannot represent that; four facets can.
2. **Paradigms are ordered by a real axis** — how tightly the learner is coupled to synthesis
   (P1 fully bi-level → P2 surrogate network in the loop → P3 frozen teacher → P4 frozen
   generator) — which, from P1 to P3, is also the axis along which cost fell and scale rose.
3. **It makes the 2024–2026 shifts first-class** (P3, P4, label handling, the vision-language
   setting) instead of appending them to a 2023 tree.
4. **The atlas map is the Q1 × Q2 matrix.** Its empty cells are research gaps, shown as such.
