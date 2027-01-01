# Social interaction analyzer

Find the people you have had the most social interaction with in the last
year, weighing **how often** you talk, **how consistently**, **how two-sided**
it is, and **how warm / emotionally laden** the language is.

Everything runs locally. Nothing is uploaded, and the default report contains
no message excerpts.

## Quick start

```bash
cd social-interaction-analyzer

# Messenger / Instagram download (folder of message_*.json)
python3 analyze_messages.py ~/Downloads/messenger --me "Your Name"

# Gmail / Apple Mail export
python3 analyze_messages.py ~/Downloads/mail.mbox --me you@example.com

# WhatsApp chat export(s)
python3 analyze_messages.py "WhatsApp Chat with Alex.txt" --me Alex

# Several sources at once, with every alias you appear under
python3 analyze_messages.py exports/ mail.mbox \
  --me Alex --me "Alex Example" --me alex@example.com --top 50
```

Output lands in `social-interaction-report/`:

- `report.md` — readable ranking with the warmth/emotion signals behind it
- `people.csv` — spreadsheet version
- `people.json` — full metrics

## How the score works

Each component is a percentile within your own data (0–100), so scores are
comparative, not absolute judgments about a relationship.

| Component | Weight | What it measures |
|---|---:|---|
| Frequency | 35% | log of total messages both ways |
| Consistency | 15% | distinct active days |
| Reciprocity | 15% | balance of messages from them vs. from you |
| Warmth | 20% | gratitude, affection, celebration, support, laughter, togetherness, warm emoji — per 100 words; with `--context`, the mutual (harmonic-mean inbound/outbound) rate, enthusiasm-damped |
| Emotional depth | 10% | joy, sadness, anxiety, anger, vulnerability, hope — per 100 words |
| Recency | 5% | how recently you last interacted |

Warmth and emotion are **rates per 100 words**, measured on both sides of
the conversation, so nobody wins warmth merely by writing more. The lexicons
are plain word lists at the top of `analyze_messages.py` — inspect and edit
them; every score traces back to words you can see.

Group chats: your message counts fractionally toward each other participant,
so a busy group does not swamp one-to-one ties. Newsletters, notifications,
and no-reply senders are excluded unless you pass `--include-automated`.

Quoted thread history, forwarded blocks, and signatures are stripped before
scoring, for every input format, so warmth is credited to the sender of each
message rather than to everyone quoted inside it.

## Context layer (`--context context.json`)

Email alone cannot tell a recruiter selling you a role from a friend. The
context file carries **your** relationship labels — the analyzer never
guesses a class for anyone unannotated (they stay `unknown`).

```json
{"people": [
  {"name": "Jane Recruiter", "email": "jane@recruiting.example",
   "class": "recruiter-selling", "note": "recruiter, she was selling"},
  {"name": "Sam Peer", "email": "sam@example.com",
   "class": "personal+professional-peer"}
 ],
 "known_names": {"rasshah9@example.com": "Ravi Shah"}}
```

Classes: `family`, `personal`, `professional-peer`,
`personal+professional-peer`, `recruiter-selling`, `sales-selling`,
`unknown`. Matching is by email first, then exact name. Edit the file and
rerun; that is the whole workflow.

With a context file, three enthusiasm tap-downs apply:

1. **Mutual warmth.** Warmth is split inbound (their warmth to you) and
   outbound (yours to them) and scored as the harmonic mean, so one-sided
   enthusiasm — the selling register — cannot carry a ranking.
2. **Marker damp (unannotated only).** Exclamation rate, superlatives
   (amazing/incredible/thrilled/…), and follow-up phrases ("just checking
   in", "circling back", …) form an enthusiasm percentile. Above the
   median it damps the warmth score by up to 30%. Annotated non-sellers
   are exempt: your label outranks the heuristic. The report's enthusiasm
   watchlist flags high-marker people in the headline top 100 as prompts
   to annotate, not verdicts.
3. **Seller multiplier + separate list.** Annotated
   recruiter/sales-selling contacts leave the headline ranking for a
   "selling to you" list, with warmth contribution multiplied by 0.4.

Reciprocity also strengthens: 60% message-count balance + 40%
warmth-direction balance. Family gets its own list, with one-sidedness
flagged rather than punished into invisibility — email may not be the
channel carrying your side.

## Calendar co-attendance (`--calendar events.json`)

Feed a Google Calendar events-list export (primary calendar, titles and
attendees only — descriptions/locations are never read). Per person:
appearances, distinct series, standing series (≥4 instances), small-group
appearances (2–8 other attendees), last seen. Regulars (>3 appearances)
and standing small-group series get their own report sections, so a small
networking group is visible as a group. Calendar presence is a
`small-group` context tag plus at most +2 consistency points, shown
separately as `social_score_with_calendar`; it never reorders the headline
ranking by itself. Group-thread share of email is reported alongside, so
group-generated volume is distinguishable from one-to-one.

## Options

```
--days 365          lookback window
--top 50            people in the report
--min-messages 3    ignore people below this many messages
--include-automated keep newsletters / notifications / no-reply senders
--context FILE      relationship-class annotations (context.json)
--calendar FILE     Google Calendar events JSON for co-attendance context
--compare FILE      previous people.json for a before/after table
--excerpts          include up to 3 short excerpts per person (off by default)
--out-dir DIR       where to write the report
```

## Getting your exports

- **Messenger / Instagram:** Settings → Accounts Centre → Your information
  and permissions → Download your information → Messages, JSON format.
- **WhatsApp:** open a chat → contact/group name → Export chat → Without media.
- **Gmail:** Google Takeout → Mail (`.mbox`). Apple Mail: select a mailbox →
  Mailbox → Export Mailbox.
- **Slack:** workspace export (admin permitting), or any folder of channel JSON.
- **Anything else:** CSV/JSON/JSONL with `sender`, `timestamp`, `text`
  columns (aliases like `person`/`from`, `date`, `body`/`content` also work;
  optional `participants` and `thread`).

## Caveats

- Lexicon scoring misses sarcasm, understatement, and private shorthand.
  Treat warmth as a signal to look closer, not a verdict.
- A person can rank high through logistics alone; the warmth and emotion
  columns are there to separate volume from closeness.
- Enthusiasm markers also fire on genuinely warm people. The damp is soft
  and annotation overrides it; check the watchlist before trusting it.
- Calendar appearances count invitations on the calendar, not verified
  attendance, and shared household/mask events inflate family counts.
- Exports are snapshots. Someone absent from the export is absent from the
  ranking, however close they are in real life.
