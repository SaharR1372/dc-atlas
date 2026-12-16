# The weekly update

The atlas adds new papers once a week through an unattended pipeline. This page describes what it
does, what it is not allowed to do, and how its output can be audited. The code is in `pipeline/`
and `scripts/weekly_update.sh`.

## Stages

1. **Discover (no model).** Three sources, merged on arXiv id:
   - the arXiv API: submissions in cs.CV, cs.LG, cs.AI and cs.CL whose title or abstract contains
     "dataset distillation", "dataset condensation", "distilled dataset", "condensed dataset",
     "data condensation" or "graph condensation", since the previous run (at least 7 days, at most
     120);
   - the [Awesome Dataset Distillation](https://github.com/Guang000/Awesome-Dataset-Distillation)
     list: entries the atlas does not have yet, resolved to arXiv by id or exact title;
   - OpenAlex: recent works that cite one of the atlas's landmark papers.

   Anything already catalogued, rejected, queued or on the watchlist is dropped. The citation
   source is optional and cheap: one combined query for all landmark papers, at most ten list
   queries per run. Any source that answers "too many requests" is skipped for the rest of the
   run, without retries, and the skip is recorded in the run log. A paper whose full text cannot
   be fetched because arXiv is rate-limiting waits for the next run rather than being written from
   its abstract.

2. **Filter and rank (no model).** A topic gate keeps papers that name dataset condensation or
   distillation and drops neighbouring topics that share the vocabulary (diffusion step
   distillation, knowledge distillation between models, LLM data synthesis). The atlas's admission
   rule (decision D013, `scripts/atlas_lib.py`) is then applied with the same code the validator
   uses: a paper is queued for curation only if it is in the main track of a tier A or B venue
   (read from the authors' arXiv comment or journal reference, OpenAlex, or the Awesome listing; a
   comment that says "submitted" or "under review" never counts), or is a preprint younger than
   twelve months with an author from a listed lab. Everything else goes to a watchlist that is
   re-checked every four weeks and promoted when a published version or affiliation appears.

3. **Read.** The full text is fetched from arXiv's HTML rendering, or from the PDF. If neither is
   available, only the abstract is used, and the entry is limited accordingly (below).

4. **Write.** One model (Claude Sonnet) writes the entry as structured output. The output schema is
   generated from the atlas's own schema and family list, so it can only name families, settings,
   kinds and facet values that exist. Each of those values must carry an exact quotation from the
   paper that supports it.

5. **Check quotations (code).** Every quotation is searched in the fetched text after normalizing
   whitespace, punctuation and hyphenation. If any is missing, the entry goes back to the writer
   once; if quotations are still missing, the paper is held.

6. **Review.** A model from a different provider (GPT, through the Codex command-line tool) checks
   the entry against the same text: every claim, every number and its protocol, every
   classification. Each issue it raises must quote what the paper says. The writer revises and the
   reviewer checks again, for at most two rounds. If the second provider is unavailable for a
   reason other than a usage limit, the review runs on Claude Opus instead, and the entry records
   that it did; a review is never reported as GPT's unless GPT produced it.

7. **Judge.** Claude Opus, in a separate call that cannot edit the entry, reads the paper text, the
   entry and the last review, and approves, holds or rejects. A rejection proposed by the writer or
   the reviewer also needs the judge's confirmation.

8. **Validate.** The entry and its arXiv metadata are written, and the repository validator
   (`scripts/validate.py`) runs. If it reports any new error, both are removed again.

9. **Gate and publish.** After curation, venues and affiliations of older entries are re-checked
   (`scripts/check_venues.py`). The run then requires the validator, the test suite and a full
   site build to pass; if any fails, nothing is published that week. The commit message states how
   many papers were added and which models reviewed them. `data/updates.json` lists each added
   paper with its date and reviewers.

## Guarantees

- **Sources.** Every entry is written from a fetched source; `status.depth` records whether that
  was the full text or only the abstract. The `abstract` field is copied verbatim from the arXiv
  API (CC0 metadata), never written by a model and never taken from another publisher.
- **Abstract-only papers** get a summary limited to what the abstract says, no `explained` block,
  and tier `catalogued`.
- **Numbers carry their protocol** (decision D007): dataset, budget, and label regime or backbone
  where the paper states them.
- **Tiers.** The pipeline assigns only `catalogued` or `notable`, and `notable` only to full-text
  papers at a major venue. `landmark` and `core` are assigned by the curator.
- **Structure.** The pipeline never creates families or settings and never edits essays or the
  taxonomy. When the writer thinks a paper needs a new family, a higher tier or a different
  placement, that suggestion is logged for the curator instead.
- **Work under review** is never added (decision D006). Titles on a private embargo list are
  dropped before any model sees them, and the run refuses to start without that list.
- **Provenance.** Each entry's `notes` say when it was added, from which depth, and which models
  wrote, reviewed and approved it.

## Held papers

A paper the reviewers or the judge do not approve is held with a one-sentence reason. The following
week it is retried once, with that reason given to the writer. If it is held again, it waits for the
curator, who can publish it with recorded edits (`scripts/publish_held.py`) or reject it.

## Audit trail

The queue, the watchlist and a log of every model round per paper (draft, quotation checks,
reviews, revisions, judgement) are kept on the machine that runs the update, outside the
repository; only entries that pass every check are published.
