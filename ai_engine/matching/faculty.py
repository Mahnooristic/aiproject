"""Faculty matching: the authenticated teacher -> the teacher name(s) printed in an extracted timetable.

Keys: registered full name, department, aliases the teacher confirmed earlier, normalised names, RapidFuzz and
a character-trigram embedding. The employee id is NOT used: timetables do not print it.

Never a guess:
* matched            a confirmed alias, or exactly one printed name equal to the registered name after
                     normalisation (titles, punctuation, spellings), or several equal names told apart by
                     the department; and no other printed name is nearly identical;
* needs_confirmation similar names (spelling variations, initials) or several equal names: the teacher
                     chooses, and the choice is remembered as an alias;
* not_found          nothing similar enough.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Optional

from ai_engine.extraction.models import ExtractionResult

from .departments import CODE_TO_DEPARTMENT, departments_agree
from .models import MatchCandidate, MatchResult
from .names import NameIndex, normalize, similarity

CANDIDATE_MIN = 82.0  # below this a printed name is not offered at all
NEAR_DUPLICATE = 88.0  # another printed name this close to an exact match (one letter apart) makes it ambiguous
MAX_CANDIDATES = 5


@dataclass
class Identity:
    """One teacher as printed: normalised name + department code."""
    key: str
    norm: str
    display: str
    department: Optional[str]
    spellings: set[str] = field(default_factory=set)
    lectures: int = 0
    sections: set[str] = field(default_factory=set)
    pages: set[int] = field(default_factory=set)


def identity_key(name: str, department: Optional[str]) -> str:
    return f"{normalize(name)}|{(department or '-').upper()}"


def identities(result: ExtractionResult) -> dict[str, Identity]:
    out: dict[str, Identity] = {}
    for s in result.sections:
        for x in s.lectures:
            if not x.faculty:
                continue
            key = identity_key(x.faculty.name, x.faculty.department)
            ident = out.get(key) or out.setdefault(key, Identity(key, normalize(x.faculty.name), x.faculty.name,
                                                                  x.faculty.department))
            ident.spellings.add(x.faculty.raw)
            ident.lectures += 1
            ident.sections.add(s.section_id)
            ident.pages.add(s.source_page)
    return out


def _candidate(i: Identity, score: Optional[float], detail: str) -> MatchCandidate:
    dept = CODE_TO_DEPARTMENT.get((i.department or "").upper())
    return MatchCandidate(key=i.key, label=i.display + (f" ({i.department})" if i.department else ""), detail=detail,
                          score=score, department=dept.title() if dept else i.department,
                          spellings=sorted(i.spellings), lectures=i.lectures, sections=sorted(i.sections),
                          source_pages=sorted(i.pages))


def match_faculty(result: ExtractionResult, *, full_name: str, department: Optional[str],
                  aliases: Iterable[str] = ()) -> MatchResult:
    people = identities(result)
    query = normalize(full_name)
    evidence: list[str] = []
    label = full_name + (f", {department}" if department else "")

    confirmed = [people[k] for k in dict.fromkeys(aliases) if k in people]
    if confirmed:
        return MatchResult(kind="faculty", status="matched", method="alias", query=label,
                           selected=confirmed[0].key,
                           message="Matched with the name you confirmed before: "
                                   + ", ".join(sorted({s for i in confirmed for s in i.spellings})) + ".",
                           candidates=[_candidate(i, 100.0, "confirmed by you earlier") for i in confirmed],
                           evidence=["alias confirmed by you"])
    if not query:
        return MatchResult(kind="faculty", status="not_found", query=label,
                           message="Your registered name is empty after removing titles; update your profile.")

    index = NameIndex([i.norm for i in people.values()] + [query])
    scored = []
    for i in people.values():
        score = 100.0 if i.norm == query else similarity(query, i.norm, index)
        agree = departments_agree(department, i.department)
        adjusted = score + (3 if agree else -10 if agree is False else 0)
        scored.append((min(adjusted, 100.0), score, agree, i))
    scored.sort(key=lambda t: (-t[0], t[3].display))

    exact = [t for t in scored if t[3].norm == query]
    if exact:
        chosen = exact
        if len(exact) > 1:
            by_dept = [t for t in exact if t[2] is True]
            if len(by_dept) == 1:
                chosen = by_dept
                evidence.append(f"{len(exact)} teachers are printed as '{exact[0][3].display}'; "
                                f"your department {department} identifies one")
        near = [t for t in scored if t[3].norm != query and t[1] >= NEAR_DUPLICATE]
        if len(chosen) == 1 and not near:
            i = chosen[0][3]
            if chosen[0][2] is False:
                evidence.append(f"note: printed department {i.department} differs from your profile")
            return MatchResult(kind="faculty", status="matched", method="exact" + ("+department" if
                               len(exact) > 1 else ""), query=label, selected=i.key,
                               message=f"Your classes are printed under '{', '.join(sorted(i.spellings))}'.",
                               candidates=[_candidate(i, 100.0, "same name")],
                               evidence=evidence + ["the registered name equals the printed name (titles and "
                                                    "punctuation ignored)"])
        offered = [t for t in exact if t not in chosen] + chosen + near
        offered.sort(key=lambda t: (-t[0], t[3].display))
        reason = ("Several teachers in this timetable have your name." if len(chosen) > 1 or len(exact) > 1 else
                  "A very similar name is also printed in this timetable.")
        return MatchResult(kind="faculty", status="needs_confirmation", query=label,
                           message=reason + " Choose the name(s) under which your classes are printed.",
                           candidates=[_candidate(t[3], round(t[0], 1), _why(t)) for t in offered[:MAX_CANDIDATES]],
                           evidence=evidence)

    # offered on the name alone (a department mismatch lowers the rank, it does not hide a teacher)
    similar = [t for t in scored if t[1] >= CANDIDATE_MIN][:MAX_CANDIDATES]
    if similar:
        return MatchResult(kind="faculty", status="needs_confirmation", query=label,
                           message=("Your registered name is not printed exactly in this timetable. "
                                    "Is your name printed as one of these? Choose only if it is you."),
                           candidates=[_candidate(t[3], round(t[0], 1), _why(t)) for t in similar])
    return MatchResult(kind="faculty", status="not_found", query=label,
                       message=(f"No teacher named like '{full_name}' is printed in this timetable. If the timetable "
                                "spells your name very differently, update the full name in your profile, or "
                                "share the timetable that lists your classes."))


def _why(t) -> str:
    adjusted, score, agree, i = t
    parts = ["same name" if score == 100.0 else f"name {round(score)} % similar"]
    if agree is True:
        parts.append("same department")
    elif agree is False:
        parts.append(f"department {i.department} differs from yours")
    return ", ".join(parts)


def group_by_key(result: ExtractionResult) -> dict[str, list]:
    """identity key -> [(section, lecture)] (for building a teacher's personal timetable)."""
    out: dict[str, list] = defaultdict(list)
    for s in result.sections:
        for x in s.lectures:
            if x.faculty:
                out[identity_key(x.faculty.name, x.faculty.department)].append((s, x))
    return out
