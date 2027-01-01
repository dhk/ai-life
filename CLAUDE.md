# CLAUDE.md

This file provides guidance to Claude Code when working with code in this
repository.

## What this is

ai-life: the public work on organizing a life with AI help —
networking and relationship management, diaries, and the systems
around them. Python 3 standard-library tools that run locally on
the owner's own exports. The one architectural idea that matters:
**the code and the method are public; the data is not.** Nothing
here uploads anything, and no real person's data, labels, or
message text is ever committed.

## Workflow Rules

**All work in this repo must go through branches and PRs.**

- Never commit directly to `main`
- Every task starts with a GitHub issue
- Every issue gets its own branch (`feat/`, `fix/`, `chore/`, `docs/` prefix)
- Every branch gets a PR before merging
- PRs should reference the issue they close (`Closes #N`)

## Architecture

- `social-interaction-analyzer/analyze_messages.py` — single-file
  analyzer. Parses local exports (mbox/.eml, WhatsApp text,
  Messenger/Instagram JSON, Slack export JSON, generic
  CSV/JSON/JSONL), scores people by frequency, consistency,
  reciprocity, mutual warmth, emotional depth, recency — each a
  percentile within the dataset. Optional `--context` (relationship
  classes: family / personal / professional-peer / selling) and
  `--calendar` (co-attendance / small-group signal) inputs.
- `social-interaction-analyzer/context.example.json` — the only
  context file in the repo, with invented people. A real
  `context.json` is data and is gitignored.
- `docs/design/` — standing design rationale (the why).
  `docs/snapshots/` — dated, frozen records. `HANDOFF.md` —
  current state, overwritten each session. `SETUP.md` — GitHub
  settings that can't be copied from a template.

Data flow is one-way and local: export → analyzer → report
(`report.md`, `people.csv`, `people.json`) in a gitignored
output directory. Reports carry aggregate signals only.

## Commands

```bash
cd social-interaction-analyzer

# Basic run on a mail export
python3 analyze_messages.py ~/Downloads/mail.mbox --me you@example.com

# Multiple sources and aliases, top 50
python3 analyze_messages.py exports/ mail.mbox \
  --me Alex --me "Alex Example" --me alex@example.com --top 50

# With relationship context and calendar signal
python3 analyze_messages.py exports/ --me alex@example.com \
  --context context.json --calendar calendar.json
```

No build, no dependencies, no test suite yet — verify changes by
running the analyzer on a small synthetic export and eyeballing
the ranking movement.

## Conventions

- **Public code, private data.** Never commit exports, reports,
  calendar dumps, or a real `context.json`. `.gitignore` enforces
  the common cases; don't work around it.
- **No excerpts in reports.** Aggregate signals only — counts,
  rates, percentiles. Message text never leaves the local run.
- **Context labels are data.** Relationship classes about real
  people live only in the owner's local `context.json`. Examples
  in code, docs, and fixtures use invented people.
- **Unknown stays unknown.** The analyzer never guesses a
  relationship class. Heuristics (enthusiasm markers) produce
  annotation prompts, not verdicts.
- Standard library only; single-file tools preferred until a
  second tool genuinely shares code.
- Scores are percentiles within the dataset — comparative, never
  absolute judgments about a relationship. Keep that framing in
  every output and doc.

## Notes for next session

- Warmth is lexicon rates per 100 words, split inbound/outbound
  and combined as a harmonic mean (mutual warmth) when context
  is on. Quoted history and signatures are stripped first.
- The enthusiasm damp (exclamations + superlatives + follow-up
  phrases) is deliberately soft and only for unannotated people;
  annotated classes outrank the heuristic.
