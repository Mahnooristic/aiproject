"""Timetable assistant (Phase 08, extended in Phase 09): answers questions about ONE user's active timetable.

Deterministic and grounded: it understands a fixed set of question types (next class, a day's classes, free
time, where / when a subject is, who teaches it, a teacher's classes, labs, counts, "am I free at ...") and
answers ONLY from the user's own sessions, citing them. It never invents a class, room or teacher: a course,
teacher or room the timetable does not contain is answered with "I could not find ..." (intent not_found), and
it says so when it cannot answer. No external AI model is called.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from rapidfuzz import fuzz

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_START, DAY_END = "08:30", "18:00"
HELP = ["What is my next lecture?", "How many classes do I have tomorrow?", "Which room is my next class in?",
        "Show my Friday schedule.", "What do I have tomorrow?", "When am I free on Wednesday?",
        "Where is Calculus?", "Who teaches Programming Fundamentals?", "When are my labs?",
        "Am I free at 11:30 on Tuesday?"]


@dataclass
class Answer:
    intent: str
    text: str
    sessions: list[dict] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9: ]", " ", s.lower()).split())


def _fmt(s: dict, with_day: bool = True) -> str:
    where = s.get("room") or "room not printed"
    who = s.get("faculty") or "teacher not printed"
    lab = " (lab)" if s.get("class_type") == "laboratory" else ""
    day = f"{s['day']} " if with_day else ""
    return f"{day}{s['start']}–{s['end']}: {s['subject']}{lab}, {where}, {who}"


def _day_in(q: str, now: datetime) -> Optional[str]:
    if "today" in q:
        return DAYS[now.weekday()]
    if "tomorrow" in q:
        return DAYS[(now.weekday() + 1) % 7]
    for d in DAYS:
        if d.lower() in q or re.search(rf"\b{d.lower()[:3]}\b", q):
            return d
    return None


def _time_in(q: str) -> Optional[str]:
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", q)
    if not m or (m.group(2) is None and m.group(3) is None and not re.search(r"\bat\s+\d", q)):
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) is None and 1 <= h <= 6:  # "at 3" in a class day means 15:00
        h += 12
    return f"{h:02d}:{mi:02d}" if 0 <= h < 24 and mi < 60 else None


def _subject_matches(q: str, sessions: list[dict]) -> list[dict]:
    """Sessions whose subject the question names (fuzzy, words of the subject inside the question)."""
    scored = []
    for s in sessions:
        subj = _norm(s["subject"])
        score = fuzz.partial_ratio(subj, q) if len(subj) <= len(q) else fuzz.partial_ratio(q, subj)
        words = [w for w in subj.split() if len(w) > 3]
        q_words = set(q.split())  # whole words: "data" must not match inside "database"
        if words and sum(w in q_words for w in words) / len(words) >= 0.5:
            score = max(score, 90)
        if score >= 80:
            scored.append((score, s))
    if not scored:  # spelling variants ("calculus" for the printed "Calculas"): EVERY named word must match
        named = _named_but_unknown(q)
        for s in sessions if named else []:
            subject_words = [w for w in _norm(s["subject"]).split() if len(w) > 3]
            if all(any(fuzz.ratio(n, w) >= 85 for w in subject_words) for n in named):
                scored.append((85, s))
    if not scored:
        return []
    top = max(sc for sc, _ in scored)
    return [s for sc, s in scored if sc >= top - 5]


# words that ask the question; anything else (3+ letters) names a course, teacher or room
_QUESTION_WORDS = set("""
what whats which who whom whose when where why how many much is are was were am do does did have has had will
would can could should my me i mine the a an of in on at to for from with by and or it its there this that these
those time times timing class classes lecture lectures lab labs laboratory room rooms venue teach teaches taught
teacher teachers faculty instructor show tell give list find see check schedule timetable week weekly day days today
tomorrow tonight morning afternoon evening next upcoming first last now start starts starting begin begins end ends
course courses subject subjects please about held take place going any all number count free busy gap break get
""".split()) | {d.lower() for d in DAYS} | {d.lower()[:3] for d in DAYS}


def _named_but_unknown(q: str) -> list[str]:
    """Words that seem to name something (a course, teacher, room) - used when nothing in the timetable matched."""
    return [w for w in q.split() if len(w) >= 3 and w not in _QUESTION_WORDS and not re.fullmatch(r"[\d:]+(am|pm)?", w)]


def _not_found(words: list[str], sessions: list[dict]) -> Answer:
    subjects = sorted({s["subject"] for s in sessions})
    return Answer("not_found", f"I could not find \"{' '.join(words)}\" in your timetable, so I can't say. Your "
                  f"courses are: {', '.join(subjects)}.")


def _teacher_matches(q: str, sessions: list[dict]) -> list[dict]:
    out = []
    for s in sessions:
        name = _norm(re.sub(r"\b(dr|prof|mr|ms|mrs|engr)\b\.?", "", (s.get("faculty") or "").lower()))
        parts = [p for p in name.split() if len(p) > 2]
        if parts and all(p in q for p in parts[-2:]):
            out.append(s)
    return out


def _order(sessions: list[dict]) -> list[dict]:
    return sorted(sessions, key=lambda s: (DAYS.index(s["day"]) if s["day"] in DAYS else 9, s["start"]))


def _gaps(day_sessions: list[dict]) -> list[tuple[str, str]]:
    gaps, cur = [], DAY_START
    for s in sorted(day_sessions, key=lambda x: x["start"]):
        if s["start"] > cur:
            gaps.append((cur, s["start"]))
        cur = max(cur, s["end"])
    if cur < DAY_END:
        gaps.append((cur, DAY_END))
    return [(a, b) for a, b in gaps if a < b]


def answer(question: str, sessions: list[dict], now: datetime, next_class: Optional[dict] = None) -> Answer:
    q = _norm(question)
    if not sessions:
        return Answer("no_timetable", "You have no active timetable yet. Share your university timetable and confirm "
                      "your classes, then I can answer questions about it.")
    if not q or q in ("hi", "hello", "help", "hey") or "what can you" in q:
        return Answer("help", "I answer questions about your active timetable. Try one of these:", suggestions=HELP)
    days_used = sorted({s["day"] for s in sessions}, key=DAYS.index)
    day = _day_in(q, now)
    at = _time_in(q)

    if ("free" in q or "busy" in q or "class at" in q) and at:
        d = day or DAYS[now.weekday()]
        busy = [s for s in sessions if s["day"] == d and s["start"] <= at < s["end"]]
        if busy:
            return Answer("at_time", f"No, at {at} on {d} you have {_fmt(busy[0], False)}.", busy)
        return Answer("at_time", f"Yes, you are free at {at} on {d}.")
    if any(w in q for w in ("free", "gap", "break", "empty")):
        d = day or DAYS[now.weekday()]
        todays = [s for s in sessions if s["day"] == d]
        if not todays:
            return Answer("free_time", f"You have no classes on {d}: the whole day is free.")
        gaps = _gaps(todays)
        if not gaps:
            return Answer("free_time", f"You have no free time between {DAY_START} and {DAY_END} on {d}.")
        return Answer("free_time", f"Free time on {d}: " + ", ".join(f"{a}–{b}" for a, b in gaps) + ".")
    if "next" in q or "upcoming" in q or "now" in q:
        if next_class is None:
            return Answer("next_class", "You have no upcoming class.")
        if "room" in q or "where" in q:
            what = "Your current class" if next_class.get("in_progress") else "Your next class"
            where = (f"is in {next_class['room']}" if next_class.get("room") else
                     "has no room printed in the timetable")
            return Answer("next_class", f"{what}, {next_class['subject']} ({next_class['day']} "
                          f"{next_class['start']}–{next_class['end']}), {where}.", [next_class])
        verb = "You are in" if next_class.get("in_progress") else "Your next class is"
        return Answer("next_class", f"{verb} {_fmt(next_class)}.", [next_class])
    if day and ("how many" in q or "count" in q or "number of" in q):
        todays = _order([s for s in sessions if s["day"] == day])
        when = "tomorrow" if "tomorrow" in q else "today" if "today" in q else f"on {day}"
        if not todays:
            return Answer("count_day", f"You have no classes {when}{f' ({day})' if when != f'on {day}' else ''}.")
        labs = sum(s.get("class_type") == "laboratory" for s in todays)
        lab_note = f", including {labs} lab{'s' if labs > 1 else ''}" if labs else ""
        return Answer("count_day", f"You have {len(todays)} class{'es' if len(todays) > 1 else ''} {when}"
                      f"{f' ({day})' if when != f'on {day}' else ''}{lab_note}: "
                      + "; ".join(_fmt(s, False) for s in todays) + ".", todays)
    if "lab" in q and not _subject_matches(q.replace("lab", ""), sessions):
        unknown = _named_but_unknown(q)
        if unknown and not _teacher_matches(q, sessions):  # "my Database Lab" but there is no such course
            return _not_found(unknown, sessions)
        labs = _order([s for s in sessions if s.get("class_type") == "laboratory"])
        if not labs:
            return Answer("labs", "You have no labs in your timetable.")
        return Answer("labs", f"You have {len(labs)} lab{'s' if len(labs) > 1 else ''}: "
                      + "; ".join(_fmt(s) for s in labs) + ".", labs)
    subjects = _subject_matches(q, sessions)
    if subjects and re.search(r"\blabs?\b", q) and any(s.get("class_type") == "laboratory" for s in subjects):
        subjects = [s for s in subjects if s.get("class_type") == "laboratory"]  # "my Database Lab": the lab only
    if subjects and day and any(s["day"] == day for s in subjects):
        subjects = [s for s in subjects if s["day"] == day]  # "my Calculus class on Friday"
    if subjects:
        subjects = _order(subjects)
        name = subjects[0]["subject"]
        if "who" in q or "teach" in q or "teacher" in q or "faculty" in q:
            teachers = sorted({s.get("faculty") for s in subjects if s.get("faculty")})
            text = (f"{name} is taught by {', '.join(teachers)}." if teachers else
                    f"The timetable does not print a teacher for {name}.")
            return Answer("teacher_of", text, subjects)
        if "where" in q or "room" in q:
            rooms = sorted({s.get("room") for s in subjects if s.get("room")})
            text = (f"{name} is in {', '.join(rooms)}." if rooms else f"The timetable does not print a room for {name}.")
            return Answer("room_of", text + " " + "; ".join(_fmt(s) for s in subjects) + ".", subjects)
        return Answer("when_subject", f"{name}: " + "; ".join(_fmt(s) for s in subjects) + ".", subjects)
    teacher = _teacher_matches(q, sessions)
    if teacher:
        teacher = _order(teacher)
        return Answer("classes_with_teacher", f"Your classes with {teacher[0]['faculty']}: "
                      + "; ".join(_fmt(s) for s in teacher) + ".", teacher)
    asks_about_something = re.search(r"\b(what time|when|where|which room|who|teach|room)\b", q)
    unknown = _named_but_unknown(q)
    if asks_about_something and unknown:
        return _not_found(unknown, sessions)
    if day:
        todays = _order([s for s in sessions if s["day"] == day])
        if not todays:
            return Answer("day", f"You have no classes on {day}.")
        return Answer("day", f"On {day} you have {len(todays)} class{'es' if len(todays) > 1 else ''}: "
                      + "; ".join(_fmt(s, False) for s in todays) + ".", todays)
    if "how many" in q or "count" in q:
        labs = sum(s.get("class_type") == "laboratory" for s in sessions)
        return Answer("count", f"You have {len(sessions)} classes a week ({labs} labs) on {', '.join(days_used)}.")
    if "week" in q or "timetable" in q or "schedule" in q:
        per_day = [f"{d}: {sum(s['day'] == d for s in sessions)}" for d in days_used]
        return Answer("week", f"Your week has {len(sessions)} classes — " + ", ".join(per_day) + ".")
    return Answer("unknown", "I could not find that in your timetable. I can answer questions like these:",
                  suggestions=HELP)
