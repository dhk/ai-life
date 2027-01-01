# ai-life

Better living with AI.

This is the public work on how I organize my life with AI help:
networking and relationship management, diaries, and the systems
around them — the tools, the reasoning, and what I learn from
running them on my own life.

The principle throughout: the code and the method are public;
the data is not. Everything here runs locally on your own
exports, and reports contain aggregate signals, never excerpts.

## Status

Honest, current — what actually works today, not the aspiration.

- [x] `social-interaction-analyzer/` — ranks the people you've
  actually been in contact with over the last year, from local
  message exports (mbox/.eml, WhatsApp, Messenger/Instagram JSON,
  Slack export, generic CSV/JSON/JSONL)
- [x] Context layer: family / personal / professional-peer /
  selling-to-you classes, mutual (inbound vs outbound) warmth,
  enthusiasm-marker damping — because professionally-enthusiastic
  warmth is not the same signal as relationship warmth
- [x] Calendar co-attendance signal: standing meetings and
  small-group regulars, for the people who barely email you but
  show up
- [ ] Diaries and daily reviews
- [ ] Relationship management: people, groups, standing
  meetings, who you owe a reply
- [ ] The organizing system around all of it

## Why this exists

Most "personal CRM" tools start from a database and ask you to
maintain it. This starts from the traces your life already
leaves — messages, calendar — and asks what they actually say
about who matters, how two-sided it is, and where the warmth is
real versus performed. The first tool exists because a naive
ranking put a recruiter at #1: she was selling, and the score
couldn't tell. Teaching it the difference is the work.

## What's here

- [`social-interaction-analyzer/`](social-interaction-analyzer/) —
  who have you actually been in contact with over the last year?
  Frequency, consistency, reciprocity, and warmth/emotional
  content, with the context layer and calendar signal above.
  See its README for scoring, inputs, and limits.

## Quickstart

```bash
cd social-interaction-analyzer

# Gmail / Apple Mail export
python3 analyze_messages.py ~/Downloads/mail.mbox --me you@example.com

# Several sources at once, with every alias you appear under
python3 analyze_messages.py exports/ mail.mbox \
  --me Alex --me "Alex Example" --me alex@example.com --top 50

# With relationship context (copy context.example.json to
# context.json first and label your own people)
python3 analyze_messages.py exports/ --me alex@example.com \
  --context context.json
```

Output lands in `social-interaction-report/`: `report.md`,
`people.csv`, `people.json`. No excerpts by default.

## Stack

| Layer | Choice |
|---|---|
| Tools | Python 3, standard library only |
| Data | Your own local exports; nothing uploaded |
| Reports | Markdown + CSV + JSON, aggregate signals only |

## Key files

| File | Purpose |
|---|---|
| `social-interaction-analyzer/analyze_messages.py` | The analyzer |
| `social-interaction-analyzer/README.md` | Scoring, inputs, context layer, limits |
| `social-interaction-analyzer/context.example.json` | Relationship-class labels template |
| `CLAUDE.md` | Guidance for AI sessions working in this repo |
| `HANDOFF.md` | Current state, overwritten each session |
| `SETUP.md` | GitHub settings that can't be copied from a template |

## Known issues / watch points

- Warmth is lexicon-based, not understood. It measures the
  language, not the relationship — context labels exist because
  the score alone can't tell selling from closeness.
- The enthusiasm damp also hits genuinely warm people. Treat
  the watchlist as annotation prompts, not verdicts.
- Quoted thread history is stripped before scoring, but that
  barely deflates professional enthusiasm — it's in the
  seller's own text. Annotation does the real work.

## License

[MIT](LICENSE)

By Dave Holmes-Kinsella (DHK) — www.dhk.io
