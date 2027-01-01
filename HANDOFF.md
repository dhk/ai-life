# Handoff

**Last updated:** 2027-01-01
**Active branch:** feat/initial-scaffold

Read this fully before doing anything. Then read `CLAUDE.md` for technical
detail.

This file is overwritten every session — it always reflects *now*, not
history. For a permanent record of a design decision or pivot, write to
`docs/snapshots/YYYY-MM-DD-<topic>.md` instead and leave this file pointing
at the current state.

## Current state

Repo created 2027-01-01 from the owner's template repo; this
branch is the initial scaffold (template moved to root,
placeholders filled, first tool added). Not yet merged.

`social-interaction-analyzer/` is working end to end:

- v1: frequency / consistency / reciprocity / warmth / emotional
  depth / recency percentiles from local exports. First real run
  done privately 2027-01-01 on a full year of mail (full bodies,
  ~23k messages analyzed after exclusions). Report stays local.
- v2 context layer: relationship classes (family / personal /
  professional-peer / recruiter- and sales-selling), mutual
  warmth (harmonic mean of inbound/outbound), enthusiasm-marker
  damping for unannotated senders, quote/signature stripping,
  stronger reciprocity (count + warmth-direction balance).
- Calendar signal: co-attendance counts, standing-series
  regulars, small-group tag. Found the owner's small networking
  group as a biweekly standing series; several regulars barely
  appear in email at all, which was the point of adding it.

## What's next

1. Merge the scaffold PR; work through `SETUP.md` settings
   (branch protection first).
2. Annotate the enthusiasm watchlist from the first run — people
   the damp hit who may be genuinely warm — so labels, not
   heuristics, carry those calls. Then rerun and compare.
3. Diaries: design the daily-review capture format and what a
   diary tool here would read/write. Nothing built yet.
4. Relationship management: people/groups/standing-meetings
   model on top of analyzer + calendar signals; who-you-owe-a-
   reply is the motivating question.

## Known issues / watch points

1. **Enthusiasm damp hits genuinely warm people** — exclamation
   and superlative density is a sales marker and a personality
   trait. It's capped and soft, and annotated people are exempt,
   but the watchlist must be read as annotation prompts.
2. **Quote-stripping barely deflates sellers** — professional
   enthusiasm lives in the seller's own text, not the quoted
   history. Don't expect stripping to fix a ranking; the
   relationship-class label does that work.
3. **Mutual warmth can punish quiet correspondents** — someone
   warm in person but terse by email scores low on the harmonic
   mean. Calendar presence is the compensating signal, kept
   deliberately modest so showing up alone can't catapult
   anyone up the ranking.
4. **Group threads inflate volume** — inbound group mail counts
   fuller than fractional group sends. The report exposes
   group-thread share; use it before trusting a rank.

## Open questions

- Diary format: free text with structure extracted after, or
  structured prompts up front?
- Does relationship management live here as tools over local
  files, or does it graduate to a service? Local-first until
  proven otherwise.
