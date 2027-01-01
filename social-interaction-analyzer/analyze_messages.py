#!/usr/bin/env python3
"""
Find the people you have interacted with most over a period, combining:
  - frequency (messages, active days, conversations/threads where available)
  - reciprocity (how two-sided the exchange is)
  - warmth (gratitude, affection, celebration, support, laughter, care)
  - emotional depth (emotionally laden language, positive or difficult)
  - recency

Everything runs locally. No message text leaves your machine, and the default
report contains no excerpts.

Supported inputs
----------------
* Gmail / Apple Mail: .mbox files, or a directory of .eml files
* WhatsApp: exported chat .txt files (one file per chat)
* Facebook Messenger / Instagram: downloaded JSON (message_1.json etc.),
  or a directory containing them
* Slack export: a directory of channel JSON files
* Generic: .csv, .json, .jsonl with sender/person/from, timestamp/date,
  text/body/content fields (direction/from_me optional)

Examples
--------
  python3 analyze_messages.py ~/Downloads/messenger --me "Alex Example"
  python3 analyze_messages.py mail.mbox --me alex@example.com --days 365
  python3 analyze_messages.py "WhatsApp Chat with Alex.txt" --me Alex
  python3 analyze_messages.py exports/ --me Alex --me alex@example.com --top 50

Outputs (in --out-dir, default ./social-interaction-report):
  people.csv   ranked table
  report.md    readable summary
  people.json  full metrics
"""

from __future__ import annotations

import argparse
import csv
import email
import gzip
import email.policy
import email.utils
import json
import mailbox
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

# --------------------------------------------------------------------------
# Warmth / emotion lexicons. Deliberately transparent: every score can be
# traced to words you can inspect and edit. Rates are per 100 words, so a
# person does not win warmth merely by writing more.
# --------------------------------------------------------------------------

WARMTH = {
    "gratitude": (2.0, "thank thanks grateful gratitude appreciate appreciated "
                       "kindness generous thoughtful sweet lovely wonderful"),
    "affection": (2.5, "love loved loving adore dear darling sweetheart honey "
                       "miss missing hug hugs kiss kisses xoxo fond"),
    "celebration": (1.5, "congratulations congrats bravo brilliant amazing "
                         "fantastic excellent proud celebrate birthday "
                         "anniversary cheers yay hooray"),
    "support": (2.0, "support supportive here listen listening understand "
                     "sorry condolences sympathy care caring worried hope "
                     "hoping strength courage comfort comforting"),
    "laughter": (1.0, "haha hahaha lol lmao funny hilarious laugh laughed "
                       "giggle chuckle joke joking"),
    "togetherness": (1.5, "together dinner lunch coffee walk visit visiting "
                          "meet meeting catchup reunion family friends "
                          "weekend holiday trip travel home"),
}
EMOTION = {
    "joy": "happy happiness joy joyful delighted thrilled excited glad pleased",
    "sadness": "sad sadness cry crying tears grief grieving lonely loneliness "
               "heartbroken devastated miserable depressed",
    "anxiety": "anxious anxiety afraid fear scared worried worry nervous "
               "stress stressed overwhelmed panic dread",
    "anger": "angry anger furious frustrated frustration annoyed irritated "
             "outrage disgusted hate hated",
    "vulnerability": "vulnerable ashamed shame guilty guilt regret afraid "
                     "struggling struggle difficult painful hurt hurting "
                     "exhausted burned burnout",
    "hope": "hope hopeful hoping dream dreams wish wishing future imagine",
}
WARM_EMOJI = "❤️🧡💛💚💙💜🩷🤍🖤💕💞💓💗💖💘💝😍🥰😘🤗😂🤣😊😄🎉🎂🥳🌸🌹☀️"
EMOTIONAL_EMOJI = WARM_EMOJI + "😢😭😔😞😟😣😖😫😩🥺😡😠🤯😱🙏"

AUTOMATED = re.compile(
    r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?@|alerts?@|"
    r"newsletter|digest@|updates?@|marketing@|promotions?@|receipts?@|"
    r"billing@|support@|hello@|team@|info@|admin@|calendar-notification|"
    r"mailer-daemon|postmaster|automated|unsubscribe|arealperson@|"
    r"verification[-_.])",
    re.I,
)
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
URL = re.compile(r"https?://\S+|www\.\S+")

# Sales-enthusiasm markers (inbound only): the always-super-enthusiastic
# register. Used as a soft damp on warmth for unannotated people; annotated
# sellers/recruiters get an explicit class multiplier instead (context.json).
SUPERLATIVES = set(
    "amazing incredible awesome fantastic wonderful excellent thrilled "
    "exciting excited delighted phenomenal outstanding superb perfect "
    "brilliant exceptional remarkable".split())
FOLLOWUP_PHRASES = (
    "just checking in", "circling back", "bumping this", "following up",
    "touching base", "just wanted to", "quick follow", "checking in")
SELLING_CLASSES = {"recruiter-selling", "sales-selling"}


@dataclass
class Message:
    sender: str
    timestamp: Optional[datetime]
    text: str
    source: str
    thread: str = ""
    participants: tuple[str, ...] = ()


@dataclass
class Person:
    name: str
    sent_to_me: int = 0          # messages from them in chats involving me
    sent_by_me: int = 0          # my messages in chats involving them
    words_from_them: int = 0
    words_from_me: int = 0
    active_days: set = field(default_factory=set)
    threads: set = field(default_factory=set)
    sources: Counter = field(default_factory=Counter)
    warmth_hits: Counter = field(default_factory=Counter)
    emotion_hits: Counter = field(default_factory=Counter)
    warmth_hits_in: Counter = field(default_factory=Counter)
    warmth_hits_out: Counter = field(default_factory=Counter)
    warm_emoji: int = 0
    warm_emoji_in: int = 0
    warm_emoji_out: int = 0
    emotional_emoji: int = 0
    questions: int = 0
    group_messages: float = 0.0
    exclamations: int = 0
    exclamations_in: int = 0
    superlatives_in: int = 0
    followups_in: int = 0
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    excerpts: list = field(default_factory=list)


# --------------------------------------------------------------------------
# Parsing helpers
# --------------------------------------------------------------------------

def clean_name(name: str) -> str:
    name = (name or "").strip().strip('"').strip()
    # Facebook exports mojibake UTF-8 names; repair when possible.
    try:
        repaired = name.encode("latin1").decode("utf-8")
        if repaired:
            name = repaired
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return re.sub(r"\s+", " ", name)


def norm(name: str) -> str:
    return clean_name(name).casefold()


def parse_time(value) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        # Slack seconds, Messenger milliseconds, or generic epoch.
        seconds = value / 1000 if value > 10_000_000_000 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return parse_time(float(text))
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt:
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
        "%m/%d/%y, %I:%M %p", "%m/%d/%Y, %I:%M %p",
        "%d/%m/%y, %H:%M", "%d/%m/%Y, %H:%M",
        "%m/%d/%y, %H:%M", "%m/%d/%Y, %H:%M",
    ):
        try:
            dt = datetime.strptime(text.replace("Z", "+0000"), fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def strip_quoted_history(text: str) -> str:
    """Drop quoted thread history, forwarded blocks, and signatures so
    warmth is credited to the actual sender of this message, not to
    everyone quoted inside it. Applied to every input format."""
    lines = (text or "").splitlines()
    kept = []
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(">"):
            break
        if re.match(r"^On .{0,160} wrote:$", s):
            break
        if re.match(r"^-{2,} ?(Forwarded message|Original Message)", s, re.I):
            break
        if re.match(r"^Begin forwarded message", s, re.I):
            break
        if re.match(r"^_{5,}$", s):
            break
        if s in ("--", "-- ") or re.match(
                r"^(Sent from my|Get Outlook for|Sent via)\b", s):
            break
        if re.match(r"^From:\s", s) and i > 2 and any(
                re.match(r"^(Sent|Date|To|Subject):", nxt.strip())
                for nxt in lines[i + 1:i + 5]):
            break
        kept.append(line)
    return "\n".join(kept).strip()


def body_from_email(msg) -> str:
    chunks = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and \
                    part.get_content_disposition() != "attachment":
                try:
                    chunks.append(part.get_content())
                except Exception:
                    payload = part.get_payload(decode=True) or b""
                    chunks.append(payload.decode("utf-8", "ignore"))
    else:
        try:
            chunks.append(msg.get_content())
        except Exception:
            payload = msg.get_payload(decode=True) or b""
            chunks.append(payload.decode("utf-8", "ignore"))
    return strip_quoted_history("\n".join(str(c) for c in chunks))


def addresses(header: str) -> list[str]:
    return [clean_name(name or addr)
            for name, addr in email.utils.getaddresses([header or ""])
            if name or addr]


def parse_mbox(path: Path) -> Iterator[Message]:
    for msg in mailbox.mbox(path):
        sender = addresses(msg.get("From", ""))
        people = tuple(dict.fromkeys(
            sender + addresses(msg.get("To", "")) +
            addresses(msg.get("Cc", ""))))
        yield Message(
            sender=sender[0] if sender else "",
            timestamp=parse_time(msg.get("Date")),
            text=body_from_email(msg),
            source="email",
            thread=msg.get("Thread-Index") or msg.get("References") or
                   msg.get("Subject", ""),
            participants=people,
        )


def parse_eml(path: Path) -> Iterator[Message]:
    with path.open("rb") as fh:
        msg = email.message_from_binary_file(fh, policy=email.policy.default)
    sender = addresses(str(msg.get("From", "")))
    people = tuple(dict.fromkeys(
        sender + addresses(str(msg.get("To", ""))) +
        addresses(str(msg.get("Cc", "")))))
    yield Message(sender[0] if sender else "", parse_time(msg.get("Date")),
                  body_from_email(msg), "email",
                  str(msg.get("Subject", "")), people)


WHATSAPP = re.compile(
    r"^\[?(\d{1,2}/\d{1,2}/\d{2,4}),?\s+"
    r"(\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|am|pm)?)\]?\s*[-–]\s*"
    r"([^:]{1,80}):\s?(.*)$"
)


def parse_whatsapp(path: Path) -> Iterator[Message]:
    current: Optional[Message] = None
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = WHATSAPP.match(line)
        if m:
            if current:
                yield current
            current = Message(
                sender=clean_name(m.group(3)),
                timestamp=parse_time(f"{m.group(1)}, {m.group(2)}"),
                text=m.group(4), source="whatsapp", thread=path.stem)
        elif current:
            current.text += "\n" + line
    if current:
        yield current


def fix_text(text: str) -> str:
    try:
        return text.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def messages_from_json_obj(obj, source: str, thread: str) -> Iterator[Message]:
    if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
        participants = tuple(
            clean_name(p.get("name", "")) for p in obj.get("participants", [])
            if isinstance(p, dict))
        title = obj.get("title") or thread
        for item in obj["messages"]:
            if not isinstance(item, dict):
                continue
            yield Message(
                sender=clean_name(item.get("sender_name") or
                                  item.get("sender") or ""),
                timestamp=parse_time(item.get("timestamp_ms") or
                                     item.get("timestamp")),
                text=fix_text(str(item.get("content") or item.get("text") or "")),
                source=source, thread=str(title), participants=participants)
        return
    rows = obj if isinstance(obj, list) else [obj]
    for item in rows:
        if not isinstance(item, dict):
            continue
        sender = (item.get("sender") or item.get("person") or
                  item.get("from") or item.get("user") or
                  item.get("author") or item.get("name") or "")
        text = (item.get("text") or item.get("body") or
                item.get("content") or item.get("message") or "")
        ts = (item.get("timestamp") or item.get("date") or
              item.get("time") or item.get("ts") or item.get("created_at"))
        participants = item.get("participants") or []
        if isinstance(participants, str):
            participants = re.split(r"[;,]", participants)
        yield Message(clean_name(str(sender)), parse_time(ts), str(text),
                      source, str(item.get("thread") or thread),
                      tuple(clean_name(str(p)) for p in participants))


def parse_json(path: Path) -> Iterator[Message]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return
    source = "messenger" if "message_" in path.name else "json"
    yield from messages_from_json_obj(obj, source, path.stem)


def parse_jsonl(path: Path) -> Iterator[Message]:
    if path.suffix.casefold() == ".gz":
        text = gzip.open(path, "rt", encoding="utf-8", errors="ignore").read()
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
    for line in text.splitlines():
        line = line.strip()
        if line:
            try:
                yield from messages_from_json_obj(json.loads(line), "jsonl",
                                                 path.stem)
            except json.JSONDecodeError:
                continue


def parse_csv(path: Path) -> Iterator[Message]:
    with path.open(newline="", encoding="utf-8", errors="ignore") as fh:
        for row in csv.DictReader(fh):
            lower = {k.casefold().strip(): v for k, v in row.items() if k}
            yield from messages_from_json_obj(lower, "csv", path.stem)


def iter_input(path: Path) -> Iterator[Message]:
    if path.is_dir():
        for child in sorted(path.rglob("*")):
            if child.is_file():
                yield from iter_input(child)
        return
    suffix = path.suffix.casefold()
    if path.name.casefold().endswith(".jsonl.gz"):
        yield from parse_jsonl(path)
    elif suffix == ".mbox":
        yield from parse_mbox(path)
    elif suffix == ".eml":
        yield from parse_eml(path)
    elif suffix == ".txt":
        msgs = list(parse_whatsapp(path))
        participants = tuple(dict.fromkeys(m.sender for m in msgs if m.sender))
        for m in msgs:
            m.participants = participants
            yield m
    elif suffix == ".json":
        yield from parse_json(path)
    elif suffix == ".jsonl":
        yield from parse_jsonl(path)
    elif suffix == ".csv":
        yield from parse_csv(path)


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

WARM_WORDS = {w: (cat, weight)
              for cat, (weight, words) in WARMTH.items()
              for w in words.split()}
EMOTION_WORDS = {w: cat for cat, words in EMOTION.items()
                 for w in words.split()}


def analyse_text(person: Person, text: str, from_them: bool) -> None:
    clean = URL.sub(" ", strip_quoted_history(text or ""))
    words = WORD.findall(clean.casefold())
    if from_them:
        person.words_from_them += len(words)
    else:
        person.words_from_me += len(words)
    # Warmth is measured separately in each direction: selling shows up as
    # high inbound warmth with low outbound warmth, and the context layer
    # scores the mutual (harmonic-mean) rate so one-sided enthusiasm
    # cannot carry a ranking.
    for word in words:
        if word in WARM_WORDS:
            cat = WARM_WORDS[word][0]
            person.warmth_hits[cat] += 1
            (person.warmth_hits_in if from_them
             else person.warmth_hits_out)[cat] += 1
        if word in EMOTION_WORDS:
            person.emotion_hits[EMOTION_WORDS[word]] += 1
    emoji = sum(clean.count(e) for e in WARM_EMOJI)
    person.warm_emoji += emoji
    if from_them:
        person.warm_emoji_in += emoji
        person.exclamations_in += clean.count("!")
        person.superlatives_in += sum(w in SUPERLATIVES for w in words)
        lowered = clean.casefold()
        person.followups_in += sum(lowered.count(p) for p in FOLLOWUP_PHRASES)
    else:
        person.warm_emoji_out += emoji
    person.emotional_emoji += sum(clean.count(e) for e in EMOTIONAL_EMOJI)
    person.questions += clean.count("?")
    person.exclamations += clean.count("!")


def percentile(values: list[float], value: float) -> float:
    if not values:
        return 0.0
    below = sum(1 for v in values if v < value)
    equal = sum(1 for v in values if v == value)
    return (below + 0.5 * equal) / len(values)


def build_people(messages: Iterable[Message], me: set[str],
                 since: datetime, include_automated: bool,
                 keep_excerpts: bool) -> dict[str, Person]:
    people: dict[str, Person] = {}
    # Group chats: my message counts once toward each other participant,
    # divided by group size so big groups do not swamp one-to-one ties.
    for msg in messages:
        if not msg.sender or msg.timestamp is None or msg.timestamp < since:
            continue
        sender_key = norm(msg.sender)
        participants = {norm(p): clean_name(p) for p in msg.participants if p}
        participants.setdefault(sender_key, clean_name(msg.sender))
        others = {k: v for k, v in participants.items() if k not in me}
        i_sent = sender_key in me
        if not i_sent and not others:
            continue
        if not include_automated and AUTOMATED.search(msg.sender):
            continue
        # In a one-to-one export with no participant list, the other party
        # is simply the sender (or unknown when I sent it).
        if i_sent and not others:
            continue
        targets = others.values() if i_sent else [clean_name(msg.sender)]
        share = 1.0 / max(1, len(targets)) if i_sent else 1.0
        for name in targets:
            if not include_automated and AUTOMATED.search(name):
                continue
            person = people.setdefault(norm(name), Person(name=name))
            if i_sent:
                person.sent_by_me += share
            else:
                person.sent_to_me += 1
            if len(others) > 1:
                person.group_messages += share if i_sent else 1
            person.active_days.add(msg.timestamp.date())
            if msg.thread:
                person.threads.add(msg.thread)
            person.sources[msg.source] += 1
            person.first_seen = min(person.first_seen or msg.timestamp,
                                    msg.timestamp)
            person.last_seen = max(person.last_seen or msg.timestamp,
                                   msg.timestamp)
            analyse_text(person, msg.text, from_them=not i_sent)
            if keep_excerpts and msg.text.strip() and len(person.excerpts) < 3:
                person.excerpts.append(msg.text.strip()[:240])
    return people


def load_context(path) -> dict:
    """Relationship-class annotations (context.json). Keys are matched by
    email address first, then by exact name. Unannotated people stay
    "unknown" — the analyzer never guesses a class."""
    if not path:
        return {}
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    index = {"_known_names": {norm(k): v for k, v in
                              data.get("known_names", {}).items()}}
    for entry in data.get("people", []):
        for key in (entry.get("email"), entry.get("name")):
            if key:
                index[norm(key)] = entry
    return index


def context_for(name: str, context: dict) -> dict:
    m = re.search(r"<([^>]+)>", name or "")
    if m and norm(m.group(1)) in context:
        return context[norm(m.group(1))]
    bare = re.sub(r"\s*<[^>]+>\s*$", "", name or "")
    return context.get(norm(bare), {})


def _warmth_points(hits: Counter, emoji: int) -> float:
    return sum(n * WARMTH[cat][0] for cat, n in hits.items()) + 1.5 * emoji


def score_people(people: dict[str, Person], now: datetime,
                 context: Optional[dict] = None) -> list[dict]:
    context = context or {}
    rows = []
    for p in people.values():
        total = p.sent_to_me + p.sent_by_me
        words = p.words_from_them + p.words_from_me
        warmth_points = _warmth_points(p.warmth_hits, p.warm_emoji)
        warmth_in = (100 * _warmth_points(p.warmth_hits_in, p.warm_emoji_in)
                     / p.words_from_them) if p.words_from_them else 0.0
        warmth_out = (100 * _warmth_points(p.warmth_hits_out, p.warm_emoji_out)
                      / p.words_from_me) if p.words_from_me else 0.0
        # Mutual warmth: harmonic mean punishes one-sided enthusiasm.
        warmth_mutual = (2 * warmth_in * warmth_out / (warmth_in + warmth_out)
                         if warmth_in + warmth_out else 0.0)
        emotion_points = sum(p.emotion_hits.values()) + p.emotional_emoji
        excl_rate = (100 * p.exclamations_in / p.words_from_them
                     if p.words_from_them else 0.0)
        super_rate = (100 * p.superlatives_in / p.words_from_them
                      if p.words_from_them else 0.0)
        follow_rate = p.followups_in / p.sent_to_me if p.sent_to_me else 0.0
        entry = context_for(p.name, context)
        rel_class = entry.get("class", "unknown")
        count_balance = (1 - abs(p.sent_to_me - p.sent_by_me) / total
                         if total else 0.0)
        warmth_balance = (1 - abs(warmth_in - warmth_out)
                          / (warmth_in + warmth_out)
                          if warmth_in + warmth_out else 0.0)
        ratio = (min(p.sent_to_me, p.sent_by_me)
                 / max(p.sent_to_me, p.sent_by_me)) if total else 0.0
        if rel_class in SELLING_CLASSES:
            lst = "selling"
        elif rel_class == "family":
            lst = "family"
        else:
            lst = "headline"
        rows.append({
            "name": p.name,
            "relationship_class": rel_class,
            "context_note": entry.get("note", ""),
            "list": lst,
            "messages_total": round(total, 1),
            "from_them": p.sent_to_me,
            "from_me": round(p.sent_by_me, 1),
            "active_days": len(p.active_days),
            "threads": len(p.threads),
            "sources": dict(p.sources),
            "words": words,
            "words_from_them": p.words_from_them,
            "words_from_me": p.words_from_me,
            "warmth_per_100_words": round(100 * warmth_points / words, 2)
                                    if words else 0.0,
            "warmth_in_per_100_words": round(warmth_in, 2),
            "warmth_out_per_100_words": round(warmth_out, 2),
            "warmth_mutual_per_100_words": round(warmth_mutual, 2),
            "emotion_per_100_words": round(100 * emotion_points / words, 2)
                                     if words else 0.0,
            "warmth_mix": dict(p.warmth_hits.most_common()),
            "emotion_mix": dict(p.emotion_hits.most_common()),
            "questions": p.questions,
            "group_message_share": round(
                p.group_messages / total, 3) if total else 0.0,
            "exclamations_in_per_100_words": round(excl_rate, 2),
            "superlatives_in_per_100_words": round(super_rate, 2),
            "followups_in_per_message": round(follow_rate, 3),
            "_enthusiasm_rate": excl_rate + 2 * super_rate + 4 * follow_rate,
            "one_sided": bool(total >= 10 and ratio <= 0.4),
            "one_sided_direction": (
                "inbound-heavy" if p.sent_to_me > p.sent_by_me
                else "outbound-heavy") if total >= 10 and ratio <= 0.4 else "",
            "first_seen": p.first_seen.date().isoformat() if p.first_seen else "",
            "last_seen": p.last_seen.date().isoformat() if p.last_seen else "",
            "_count_balance": count_balance,
            "_warmth_balance": warmth_balance,
            "_recency_days": (now - p.last_seen).days if p.last_seen else 9999,
            "_excerpts": p.excerpts,
        })
    if not rows:
        return rows
    freq = [math.log1p(r["messages_total"]) for r in rows]
    days = [math.log1p(r["active_days"]) for r in rows]
    # With a context file, warmth is the mutual rate; without one, the
    # combined rate (v1 behaviour, now on quote-stripped text).
    warmth_key = ("warmth_mutual_per_100_words" if context
                  else "warmth_per_100_words")
    warmth = [r[warmth_key] for r in rows]
    emotion = [r["emotion_per_100_words"] for r in rows]
    enthusiasm = [r["_enthusiasm_rate"] for r in rows]
    for r in rows:
        r["frequency_score"] = round(100 * percentile(freq, math.log1p(
            r["messages_total"])), 1)
        r["consistency_score"] = round(100 * percentile(days, math.log1p(
            r["active_days"])), 1)
        r["warmth_score_raw"] = round(100 * percentile(
            warmth, r[warmth_key]), 1)
        r["enthusiasm_score"] = round(100 * percentile(
            enthusiasm, r.pop("_enthusiasm_rate")), 1)
        # Enthusiasm tap-down. Annotated sellers/recruiters: explicit 0.4
        # multiplier on warmth and their own list. Unannotated: soft damp,
        # up to -30% of warmth score at the top enthusiasm percentile,
        # nothing at or below the median. Annotated non-sellers: no damp —
        # The owner's label outranks the marker heuristic.
        if r["relationship_class"] in SELLING_CLASSES:
            factor = 0.4
        elif context and r["relationship_class"] == "unknown":
            factor = 1 - 0.30 * max(0.0, r["enthusiasm_score"] - 50) / 50
        else:
            factor = 1.0
        r["warmth_damp_factor"] = round(factor, 3)
        r["warmth_score"] = round(r["warmth_score_raw"] * factor, 1)
        r["emotion_score"] = round(100 * percentile(
            emotion, r["emotion_per_100_words"]), 1)
        # Reciprocity: message-count balance plus warmth-direction balance.
        if context:
            r["reciprocity_score"] = round(100 * (
                0.6 * r.pop("_count_balance")
                + 0.4 * r.pop("_warmth_balance")), 1)
        else:
            r["reciprocity_score"] = round(100 * r.pop("_count_balance"), 1)
            r.pop("_warmth_balance")
        recency = math.exp(-max(0, r.pop("_recency_days")) / 180)
        r["recency_score"] = round(100 * recency, 1)
        # Transparent weights; edit to taste.
        r["social_score"] = round(
            0.35 * r["frequency_score"] +
            0.15 * r["consistency_score"] +
            0.15 * r["reciprocity_score"] +
            0.20 * r["warmth_score"] +
            0.10 * r["emotion_score"] +
            0.05 * r["recency_score"], 1)
    rows.sort(key=lambda r: r["social_score"], reverse=True)
    rank = 0
    for r in rows:
        if r["list"] == "headline":
            rank += 1
            r["headline_rank"] = rank
        else:
            r["headline_rank"] = None
    return rows



def load_calendar(path, me_emails: set[str],
                  known_names: Optional[dict] = None) -> dict:
    """Calendar co-attendance from a Google Calendar events-list export
    (JSON list of events, or JSONL pages). Per attendee email: appearances,
    distinct series, standing series (>=4 instances), small-group
    appearances (2-8 other attendees besides me), last seen. Titles and
    attendee lists only; descriptions/locations are never read."""
    if not path:
        return {"people": {}, "series": []}
    text = Path(path).expanduser().read_text(encoding="utf-8", errors="ignore")
    items = []
    try:
        data = json.loads(text)
        items = data.get("items", []) if isinstance(data, dict) else data
    except json.JSONDecodeError:
        dec, i = json.JSONDecoder(), 0
        while i < len(text):
            while i < len(text) and text[i] not in "{[":
                i += 1
            if i >= len(text):
                break
            obj, i = dec.raw_decode(text, i)
            if isinstance(obj, dict):
                items += obj.get("items", [])
    def others(event):
        out = []
        for a in event.get("attendees", []):
            em = (a.get("email") or "").casefold()
            if not em or a.get("self") or em in me_emails:
                continue
            if AUTOMATED.search(em) or em.startswith("bot@"):
                continue
            out.append((em, a.get("displayName") or ""))
        return out
    events = [e for e in items if e.get("status") != "cancelled" and others(e)]
    series_instances = Counter()
    for e in events:
        key = e.get("recurringEventId") or norm(e.get("summary", ""))
        series_instances[key] += 1
    people = {}
    series_roster = {}
    for e in events:
        key = e.get("recurringEventId") or norm(e.get("summary", ""))
        title = e.get("summary", "(untitled)")
        start = (e.get("start", {}).get("dateTime")
                 or e.get("start", {}).get("date") or "")[:10]
        att = others(e)
        small = 2 <= len(att) <= 8
        roster = series_roster.setdefault(key, {
            "title": title, "instances": 0, "members": Counter(),
            "first": start, "last": start, "small_group": small})
        roster["instances"] += 1
        roster["first"] = min(roster["first"], start)
        roster["last"] = max(roster["last"], start)
        for em, display in att:
            roster["members"][em] += 1
            rec = people.setdefault(em, {
                "email": em,
                "display_name": display or (known_names or {}).get(em, ""), "appearances": 0,
                "series": set(), "standing_series": set(),
                "small_group_appearances": 0, "last_seen": start})
            rec["appearances"] += 1
            rec["series"].add(key)
            if series_instances[key] >= 4:
                rec["standing_series"].add(key)
            if small:
                rec["small_group_appearances"] += 1
            rec["last_seen"] = max(rec["last_seen"], start)
            if display and not rec["display_name"]:
                rec["display_name"] = display
    for rec in people.values():
        rec["series_count"] = len(rec.pop("series"))
        rec["standing_series_count"] = len(rec.pop("standing_series"))
        rec["small_group_tag"] = bool(
            rec["small_group_appearances"] > 3
            or rec["standing_series_count"] > 0)
    series = [r for r in series_roster.values()
              if r["instances"] >= 4 and r["small_group"]]
    for r in series:
        r["members"] = dict(r["members"].most_common())
    series.sort(key=lambda r: r["instances"], reverse=True)
    return {"people": people, "series": series,
            "events_with_attendees": len(events)}


def attach_calendar(rows: list[dict], calendar: dict) -> None:
    """Tag rows with calendar co-attendance. Calendar presence is context
    plus modest consistency evidence (max +2 points, shown separately as
    social_score_with_calendar); it never reorders the headline ranking
    by itself."""
    people = calendar.get("people", {})
    rates = [math.log1p(r["appearances"]) for r in people.values()]
    for r in rows:
        m = re.search(r"<([^>]+)>", r["name"] or "")
        rec = people.get(norm(m.group(1))) if m else None
        r["calendar"] = None
        r["social_score_with_calendar"] = r["social_score"]
        if rec:
            score = round(100 * percentile(
                rates, math.log1p(rec["appearances"])), 1)
            r["calendar"] = {**rec, "co_attendance_score": score}
            if rec["small_group_tag"]:
                r["social_score_with_calendar"] = round(
                    r["social_score"] + 2 * score / 100, 1)


def _person_lines(i, r, excerpts):
    warmth = ", ".join(f"{k} {v}" for k, v in
                       list(r["warmth_mix"].items())[:3]) or "none detected"
    emotion = ", ".join(f"{k} {v}" for k, v in
                        list(r["emotion_mix"].items())[:3]) or "none detected"
    lines = [
        f"## {i}. {r['name']} — {r['social_score']}",
        f"- Class: {r['relationship_class']}"
        + (f" ({r['context_note']})" if r.get("context_note") else "")
        + ("; one-sided, " + r["one_sided_direction"]
           if r.get("one_sided") else ""),
        f"- {r['messages_total']:.0f} messages "
        f"({r['from_them']} from them, {r['from_me']:.0f} from you) "
        f"across {r['active_days']} active days; last seen {r['last_seen']}",
        f"- Frequency {r['frequency_score']} · consistency "
        f"{r['consistency_score']} · reciprocity {r['reciprocity_score']} "
        f"· warmth {r['warmth_score']} · emotional depth "
        f"{r['emotion_score']} · recency {r['recency_score']}",
        f"- Warmth per 100 words: inbound {r['warmth_in_per_100_words']} · "
        f"outbound {r['warmth_out_per_100_words']} · mutual "
        f"{r['warmth_mutual_per_100_words']} (raw percentile "
        f"{r['warmth_score_raw']}, damp factor {r['warmth_damp_factor']})",
        f"- Enthusiasm markers (inbound): exclamations "
        f"{r['exclamations_in_per_100_words']}/100w · superlatives "
        f"{r['superlatives_in_per_100_words']}/100w · follow-up phrases "
        f"{r['followups_in_per_message']}/msg · percentile "
        f"{r['enthusiasm_score']}",
        (f"- Calendar: {r['calendar']['appearances']} appearances, "
         f"{r['calendar']['small_group_appearances']} small-group, "
         f"{r['calendar']['standing_series_count']} standing series, "
         f"last {r['calendar']['last_seen']}"
         + (" · small-group regular" if r['calendar']['small_group_tag']
            else "")
         + f" · score with calendar {r['social_score_with_calendar']}"
         if r.get("calendar") else "- Calendar: no co-attendance found"),
        f"- Group-thread share of email: {r['group_message_share']}",
        f"- Warmth signals: {warmth}",
        f"- Emotional signals: {emotion}",
    ]
    if excerpts:
        lines += [f"  > {e}" for e in r["_excerpts"]]
    lines.append("")
    return lines


def write_outputs(rows: list[dict], out: Path, top: int,
                  excerpts: bool, compare: Optional[list] = None,
                  calendar: Optional[dict] = None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    headline = [r for r in rows if r["list"] == "headline"][:top]
    family = [r for r in rows if r["list"] == "family"]
    selling = [r for r in rows if r["list"] == "selling"]
    fields = ["headline_rank", "name", "relationship_class", "list",
              "social_score", "messages_total", "from_them", "from_me",
              "active_days", "threads", "frequency_score",
              "consistency_score", "reciprocity_score", "warmth_score",
              "warmth_score_raw", "warmth_damp_factor",
              "warmth_per_100_words", "warmth_in_per_100_words",
              "warmth_out_per_100_words", "warmth_mutual_per_100_words",
              "enthusiasm_score", "exclamations_in_per_100_words",
              "superlatives_in_per_100_words", "followups_in_per_message",
              "one_sided", "one_sided_direction", "emotion_score",
              "emotion_per_100_words", "recency_score", "last_seen",
              "sources"]
    with (out / "people.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "sources": ", ".join(row["sources"])})
    public = [{k: v for k, v in r.items() if not k.startswith("_")}
              for r in rows]
    (out / "people.json").write_text(
        json.dumps(public, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = ["# People you interacted with most", "",
             "Ranked by frequency, consistency, reciprocity (message counts "
             "and warmth direction), mutual warmth (harmonic mean of "
             "inbound/outbound, quote-stripped), emotional depth, and "
             "recency. Scores are percentiles within this dataset, not "
             "absolute measures of a relationship. Family and annotated "
             "selling/recruiting contacts have their own lists below; "
             "unannotated people are never assigned a guessed class.", "",
             "# Headline ranking (personal, professional-peer, unknown)", ""]
    for i, r in enumerate(headline, 1):
        lines += _person_lines(i, r, excerpts)
    if family:
        lines += ["# Family", "",
                  "Shown, not punished into invisibility: one-sidedness is "
                  "flagged, and email may not be the channel that carries "
                  "your side.", ""]
        for i, r in enumerate(family, 1):
            lines += _person_lines(i, r, excerpts)
    if selling:
        lines += ["# Selling to you (annotated recruiter/sales)", "",
                  "Excluded from the headline ranking; warmth contribution "
                  "multiplied by 0.4. Enthusiasm here is the job, not "
                  "closeness.", ""]
        for i, r in enumerate(selling, 1):
            lines += _person_lines(i, r, excerpts)
    watch = sorted(
        (r for r in rows if r["list"] == "headline"
         and r["relationship_class"] == "unknown"
         and (r["headline_rank"] or 999) <= 100),
        key=lambda r: r["enthusiasm_score"], reverse=True)[:10]
    if watch:
        lines += ["# Enthusiasm watchlist (unannotated, not a class)", "",
                  "Highest sales-enthusiasm markers among headline top 100. "
                  "This is a prompt to annotate context.json if you "
                  "recognize selling — not a verdict.", "",
                  "| Person | Headline rank | Enthusiasm %ile | Excl/100w | "
                  "Superlatives/100w | Follow-ups/msg | Warmth in/out |",
                  "|---|---:|---:|---:|---:|---:|---|"]
        for r in watch:
            lines.append(
                f"| {r['name']} | {r['headline_rank']} | "
                f"{r['enthusiasm_score']} | "
                f"{r['exclamations_in_per_100_words']} | "
                f"{r['superlatives_in_per_100_words']} | "
                f"{r['followups_in_per_message']} | "
                f"{r['warmth_in_per_100_words']}/{r['warmth_out_per_100_words']} |")
        lines.append("")

    if calendar and calendar.get("people"):
        regulars = sorted(
            (r for r in calendar["people"].values() if r["appearances"] > 3),
            key=lambda r: r["appearances"], reverse=True)
        by_email = {}
        for r in rows:
            m = re.search(r"<([^>]+)>", r["name"] or "")
            if m:
                by_email[norm(m.group(1))] = r
        lines += ["# Calendar regulars (>3 appearances, primary calendar)",
                  "",
                  f"{calendar.get('events_with_attendees', 0)} events with "
                  "other attendees in window. Calendar presence is a "
                  "context tag plus at most +2 consistency points, shown "
                  "separately; it does not reorder the headline ranking. "
                  "High counts can include shared household/mask events.",
                  "",
                  "| Person | Appearances | Series | Standing | Small-group "
                  "| Last seen | Email headline rank | Group-thread share |",
                  "|---|---:|---:|---:|---:|---|---|---:|"]
        for rec in regulars[:40]:
            r = by_email.get(rec["email"])
            label = r["name"] if r else (
                f"{rec['display_name']} <{rec['email']}>" if rec["display_name"]
                else rec["email"])
            lines.append(
                f"| {label} | {rec['appearances']} | {rec['series_count']} | "
                f"{rec['standing_series_count']} | "
                f"{rec['small_group_appearances']} | {rec['last_seen']} | "
                f"{r['headline_rank'] if r and r['headline_rank'] else '–'} | "
                f"{r['group_message_share'] if r else '–'} |")
        lines.append("")
        if calendar.get("series"):
            lines += ["# Standing small-group series", "",
                      "Recurring series with >=4 instances and 2-8 other "
                      "attendees. Roster counts are appearances in the "
                      "series; email volume among co-members is likely "
                      "partly group-generated (see group-thread share).", ""]
            for ser in calendar["series"][:10]:
                roster = ", ".join(
                    f"{(by_email[em]['name'] if em in by_email else (calendar['people'].get(em, {}).get('display_name') or em))} ×{n}"
                    for em, n in list(ser["members"].items())[:12])
                lines += [f"## {ser['title']} — {ser['instances']} instances, "
                          f"{ser['first']} to {ser['last']}",
                          f"- Roster: {roster}", ""]
        overlap = [r for r in rows if r.get("calendar")
                   and r["calendar"]["appearances"] > 3
                   and (r["headline_rank"] or 999) <= 50]
        if overlap:
            lines += ["# Email top 50 who are also calendar regulars", ""]
            for r in overlap:
                lines.append(
                    f"- #{r['headline_rank']} {r['name']}: "
                    f"{r['calendar']['appearances']} calendar appearances "
                    f"({r['calendar']['small_group_appearances']} small-group), "
                    f"email group-thread share {r['group_message_share']}, "
                    f"score {r['social_score']} → "
                    f"{r['social_score_with_calendar']} with calendar")
            lines.append("")
    if compare:
        by_name = {norm(r["name"]): r for r in rows}
        lines += ["# Before / after vs previous report", "",
                  "| Was | Person | Now | Score was → now | What moved them |",
                  "|---:|---|---|---|---|"]
        for i, old in enumerate(compare[:15], 1):
            r = by_name.get(norm(old["name"]))
            if not r:
                lines.append(f"| {i} | {old['name']} | not qualified | "
                             f"{old['social_score']} → – | – |")
                continue
            now = (f"headline #{r['headline_rank']}"
                   if r["list"] == "headline" else f"{r['list']} list")
            mech = []
            if r["list"] == "selling":
                mech.append(f"annotated {r['relationship_class']}: excluded "
                            "from headline, warmth ×0.4")
            if r["list"] == "family":
                mech.append("annotated family: own list"
                            + (", one-sided flagged" if r["one_sided"] else ""))
            mech.append(
                f"warmth {old.get('warmth_per_100_words', '?')}/100w combined"
                f" → mutual {r['warmth_mutual_per_100_words']} "
                f"(in {r['warmth_in_per_100_words']}, "
                f"out {r['warmth_out_per_100_words']}, quote-stripped)")
            if r["warmth_damp_factor"] < 1 and r["list"] == "headline":
                mech.append(f"enthusiasm damp ×{r['warmth_damp_factor']} "
                            f"({r['enthusiasm_score']}th %ile markers)")
            mech.append(f"reciprocity {old.get('reciprocity_score', '?')}"
                        f" → {r['reciprocity_score']}")
            lines.append(
                f"| {i} | {old['name']} | {now} | {old['social_score']} → "
                f"{r['social_score']} | {'; '.join(mech)} |")
        lines.append("")
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="export files or directories")
    ap.add_argument("--me", action="append", required=True,
                    help="your name/email/handle; repeat for aliases")
    ap.add_argument("--days", type=int, default=365,
                    help="lookback window in days (default 365)")
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--min-messages", type=float, default=3,
                    help="ignore people below this many messages")
    ap.add_argument("--include-automated", action="store_true",
                    help="keep newsletters, notifications, no-reply senders")
    ap.add_argument("--excerpts", action="store_true",
                    help="include up to 3 short excerpts per person "
                         "(off by default)")
    ap.add_argument("--out-dir", default="social-interaction-report")
    ap.add_argument("--context", default=None,
                    help="context.json with relationship-class annotations; "
                         "enables mutual-warmth scoring, enthusiasm "
                         "tap-down, and family/selling lists")
    ap.add_argument("--calendar", default=None,
                    help="Google Calendar events-list JSON export for "
                         "co-attendance context")
    ap.add_argument("--compare", default=None,
                    help="previous people.json for a before/after table")
    args = ap.parse_args(argv)

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=args.days)
    messages = []
    for raw in args.inputs:
        path = Path(raw).expanduser()
        if not path.exists():
            print(f"warning: not found: {path}", file=sys.stderr)
            continue
        messages.extend(iter_input(path))
    people = build_people(messages, {norm(m) for m in args.me}, since,
                          args.include_automated, args.excerpts)
    people = {k: p for k, p in people.items()
              if p.sent_to_me + p.sent_by_me >= args.min_messages}
    context = load_context(args.context)
    rows = score_people(people, now, context)
    if not rows:
        print("No qualifying messages found. Check --me aliases and that "
              "the export covers the requested period.", file=sys.stderr)
        return 1
    out = Path(args.out_dir).expanduser()
    compare = None
    if args.compare:
        compare = json.loads(Path(args.compare).expanduser()
                             .read_text(encoding="utf-8"))
    calendar = load_calendar(
        args.calendar,
        {norm(m) for m in args.me if "@" in m and "<" not in m},
        context.get("_known_names", {}))
    if calendar["people"]:
        attach_calendar(rows, calendar)
    write_outputs(rows, out, args.top, args.excerpts, compare, calendar)
    print(f"Analysed {len(messages):,} messages; "
          f"{len(rows)} people qualified.")
    for i, r in enumerate([r for r in rows if r["list"] == "headline"][:10], 1):
        print(f"{i:>2}. {r['name']:<30} score {r['social_score']:>5}  "
              f"messages {r['messages_total']:.0f}  "
              f"warmth {r['warmth_score']:.0f}")
    print(f"\nWrote {out}/people.csv, {out}/report.md, {out}/people.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
