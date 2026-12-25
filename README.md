<div align="center">

# Dataset Condensation Atlas

**How do you make a small dataset train like a large one?**<br>
A living, citation-checked map of dataset condensation and dataset distillation, from 2018 to this week.

[**Open the atlas →**](https://saharr1372.github.io/dc-atlas/)

[![Deploy](https://github.com/SaharR1372/dc-atlas/actions/workflows/deploy.yml/badge.svg)](https://github.com/SaharR1372/dc-atlas/actions/workflows/deploy.yml)
[![Papers](https://img.shields.io/endpoint?url=https%3A%2F%2Fsaharr1372.github.io%2Fdc-atlas%2Fbadges%2Fpapers.json)](https://saharr1372.github.io/dc-atlas/papers)
[![Updated](https://img.shields.io/endpoint?url=https%3A%2F%2Fsaharr1372.github.io%2Fdc-atlas%2Fbadges%2Fupdated.json)](https://saharr1372.github.io/dc-atlas/feed.xml)
[![License: MIT](https://img.shields.io/badge/code-MIT-3d5a99)](LICENSE)

</div>

https://github.com/user-attachments/assets/de349e52-2430-469b-bcaa-88430c1da835

---

Dataset condensation synthesizes or selects a tiny training set, sometimes one image per class, on
which a model learns nearly what it would learn from the full data. Since 2018 the field has
answered that question five different ways, and it has spread from images to image–text pairs,
audio, video, graphs, text and time series.

Most reading lists answer *what was published*. This atlas answers **how the answers relate**:
every paper is placed by what it condenses and how, its claims are checked against the paper
itself, and numbers are never ranked across incompatible evaluation protocols.

## What you will find

| | |
|---|---|
| **Learn** | [A visual course in ten lessons](https://saharr1372.github.io/dc-atlas/learn/) for people new to the field: what condensation is, how the main methods work for images and for image–text pairs, and how to read a results table. Figures replay runs of the papers' published code. |
| **State of the field** | A synthesis argued from papers read in full: how condensation reached ImageNet scale, why the teacher and recipe now set most of the accuracy, what synthesis still adds, and why multimodal condensation has not scaled. |
| **Method families** | Fifteen families in five paradigms, each with its defining objective, history, branches, strengths and weaknesses. |
| **Settings** | Images, image–text, audio–visual, video, graphs, text, time series, pre-training, dense prediction: what changes in each. |
| **Papers** | Peer-reviewed work from the main venues, each with a summary written from the paper; landmark and core papers explained from their full text. |
| **Evaluation** | Why soft labels, evaluation recipes and budget accounting make most reported numbers incomparable, and how to read them. |
| **Open problems** | What the field has not solved, with the evidence for each. |

<table>
<tr>
<td width="50%"><img src="docs/images/family.png" alt="A method family page"><br><sub>A family: the objective, its history and its branches.</sub></td>
<td width="50%"><img src="docs/images/paper.png" alt="A paper page"><br><sub>A paper: what it changes, explained from its full text.</sub></td>
</tr>
</table>

## How it is organized

A paper is never forced under one heading. Each one is placed by answering four independent questions:

1. **Setting**: what is condensed (image classes, image–text pairs, graphs, …).
2. **Paradigm and family**: how the small set is obtained, ordered by how tightly the learner is
   coupled to synthesis: selection → bi-level → surrogate matching → decoupled → generative priors.
3. **Design choices** that attach to any family: what is stored, what the label is, how it is optimized.
4. **Lens**: method, analysis, benchmark, trustworthiness, application or survey.

The rationale is in [`docs/taxonomy.md`](docs/taxonomy.md), and the rules for placing a paper are in
[`docs/classification-guide.md`](docs/classification-guide.md).

## How it stays correct

- **No claim without a source.** Every entry records how deeply the paper was read (metadata,
  abstract, main results, full text) and says nothing beyond it. Abstracts are shown only from arXiv (CC0).
- **Top venues first.** The atlas covers papers in the main track of leading venues, recent
  preprints from established labs, and the papers its narrative rests on. Other preprints are
  added once a peer-reviewed version appears.
- **Numbers carry their protocol.** Soft-label and hard-label results, frozen and fine-tuned
  encoders, images-per-class and pair budgets are never put in one ranked column.
- **Weekly update with cross-model review.** Every Friday new papers are discovered, written from
  their full text, checked mechanically (every classification is backed by a sentence found
  verbatim in the paper), reviewed by a second model, and judged before anything is published.
  Details in [`docs/pipeline.md`](docs/pipeline.md).

## Contribute

Spotted a mistake, or a paper that belongs here?
[Report a mistake](https://github.com/SaharR1372/dc-atlas/issues/new?template=report-mistake.yml) ·
[Suggest a paper](https://github.com/SaharR1372/dc-atlas/issues/new?template=suggest-paper.yml) ·
follow new papers with the [RSS feed](https://saharr1372.github.io/dc-atlas/feed.xml).

Discovery also draws on the community-maintained
[Awesome Dataset Distillation](https://github.com/Guang000/Awesome-Dataset-Distillation) list;
the classification and all writing are the atlas's own.

## Repository layout

```
data/        one YAML file per paper, family, setting and open problem; venue tiers; citations
schema/      JSON Schema for every entity; data is validated before every build
content/     long-form text (MDX): the course, the state of the field, families, settings, evaluation
site/        the Astro website
pipeline/    the weekly update: discovery, writing, review, judgment
scripts/     validation, graph build, venue re-check, coverage and maintenance tools
tests/       test suite (model calls are stubbed)
docs/        taxonomy, classification rules, pipeline
```

## Run it locally

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Python 3.10+
.venv/bin/python scripts/validate.py        # schema, references and evidence rules
.venv/bin/python -m pytest -q               # tests

cd site && npm install && npm run dev       # builds the data from data/ and serves the site (Node 22.12+)
```

## Citing

If the atlas helps your work, please cite it as:

```bibtex
@misc{rahimimalakshan_dcatlas,
  author       = {Rahimi Malakshan, Sahar},
  title        = {Dataset Condensation Atlas},
  howpublished = {\url{https://saharr1372.github.io/dc-atlas/}},
  note         = {A living research atlas of dataset condensation and distillation}
}
```

## License

Code: [MIT](LICENSE). Written content and data: CC BY 4.0. Abstracts shown on paper pages are arXiv
metadata (CC0) and remain the authors' words.

## Acknowledgments

Curated by [Sahar Rahimi Malakshan](https://saharr1372.github.io/). Discovery is seeded from the community-maintained
[Awesome Dataset Distillation](https://github.com/Guang000/Awesome-Dataset-Distillation) list (Li, Zhao, Wang); the
classification and all narratives are the atlas's own.
