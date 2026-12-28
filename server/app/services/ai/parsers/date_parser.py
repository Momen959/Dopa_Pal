from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import dateparser

# Phrases that imply "end of day" rather than keeping capture time.
_EOD_HINTS = (
    "night", "midnight", "end of day", "eod", "by tonight", "tonight",
)

_DATEPARSER_SETTINGS = {
    "PREFER_DATES_FROM": "future",
    "RETURN_AS_TIMEZONE_AWARE": False,
    "DATE_ORDER": "DMY",
}

_DEADLINE_CLAUSE_RE = re.compile(
    r"(?:by|due|before|on|until)\s+(?P<clause>[A-Za-z0-9 ,:/-]+?)"
    r"(?=(?:,|\.|$|\s+(?:should|which|and|it|that)\b))",
    re.IGNORECASE,
)

_ISO_DATE_RE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b")
_SLASH_DATE_RE = re.compile(r"\b(?P<a>\d{1,2})/(?P<b>\d{1,2})(?:/(?P<y>\d{2,4}))?\b")
_TIME_RE = re.compile(
    r"(?:at|الساعة|الساعه)\s*(?P<h>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>am|pm|صباحاً|صباحا|مساءً|مساءا|مساء|بالليل)?\b",
    re.IGNORECASE,
)

_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
    # Arabic weekdays
    "الإثنين": 0, "الاثنين": 0, "إثنين": 0, "اثنين": 0,
    "الثلاثاء": 1, "ثلاثاء": 1,
    "الأربعاء": 2, "الاربعاء": 2, "أربعاء": 2, "اربعاء": 2,
    "الخميس": 3, "خميس": 3,
    "الجمعة": 4, "الجمعه": 4, "جمعة": 4, "جمعه": 4,
    "السبت": 5, "سبت": 5,
    "الأحد": 6, "الاحد": 6, "أحد": 6, "احد": 6,
}

_WEEKDAY_RE = re.compile(
    r"(?P<next>(?:next\s+))?(?:يوم\s+)?(?P<weekday>"
    + "|".join(sorted(_WEEKDAYS.keys(), key=len, reverse=True))
    + r")(?:\s+(?P<ar_next>الجاي|القادم))?(?![A-Za-z\u0600-\u06FF])",
    re.IGNORECASE,
)

_NEXT_WEEK_RE = re.compile(r"(?:\bnext\s+week\b|الأسبوع\s+الجاي|الاسبوع\s+الجاي|الأسبوع\s+القادم|الاسبوع\s+القادم)", re.IGNORECASE)
_TOMORROW_RE = re.compile(r"(?:\btomorrow\b|بكرة|بكره|بكرا|غداً|غدا)", re.IGNORECASE)
_DAY_AFTER_RE = re.compile(r"(?:\bday\s+after\s+tomorrow\b|بعد\s+(?:بكرة|بكره|غد)|بعده)", re.IGNORECASE)
_TODAY_RE = re.compile(r"(?:\btoday\b|النهاردة|النهارده|اليوم)", re.IGNORECASE)
_TONIGHT_RE = re.compile(r"(?:\btonight\b|الليلة|الليله)", re.IGNORECASE)


@dataclass
class DateParseResult:
    deadline: datetime | None
    confidence: float
    matched_text: str | None
    ambiguous: bool = False


def _extract_time(text: str) -> tuple[int, int] | None:
    m = _TIME_RE.search(text or "")
    if not m:
        return None
    hour = int(m.group("h"))
    minute = int(m.group("min") or 0)
    ampm = (m.group("ampm") or "").lower()
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    if ampm in {"pm", "مساءً", "مساءا", "مساء", "بالليل"} and hour < 12:
        hour += 12
    elif ampm in {"am", "صباحاً", "صباحا"} and hour == 12:
        hour = 0
    elif not ampm and 1 <= hour <= 7:
        # FR-CAP-10 / Table 17: bare "at 5" defaults to 17:00
        hour += 12
    return hour, minute


def _apply_time_rule(dt: datetime, source_text: str, reference: datetime, force_eod: bool = False) -> datetime:
    if force_eod:
        return dt.replace(hour=23, minute=59, second=59, microsecond=0)
    lowered = source_text.lower()
    if any(hint in lowered for hint in _EOD_HINTS):
        return dt.replace(hour=23, minute=59, second=59, microsecond=0)
    explicit = _extract_time(source_text)
    if explicit is not None:
        return dt.replace(hour=explicit[0], minute=explicit[1], second=0, microsecond=0)
    # FR-CAP-10: keep capture time when no time of day is specified
    return dt.replace(
        hour=reference.hour,
        minute=reference.minute,
        second=reference.second,
        microsecond=0,
    )


def _parse_iso_or_slash(text: str, reference: datetime) -> DateParseResult | None:
    iso = _ISO_DATE_RE.search(text)
    if iso:
        try:
            dt = datetime(int(iso.group("y")), int(iso.group("m")), int(iso.group("d")))
            return DateParseResult(
                deadline=_apply_time_rule(dt, text, reference),
                confidence=0.95,
                matched_text=iso.group(0),
                ambiguous=False,
            )
        except ValueError:
            pass

    sl = _SLASH_DATE_RE.search(text)
    if sl:
        day = int(sl.group("a"))
        month = int(sl.group("b"))
        year_raw = sl.group("y")
        year = int(year_raw) + 2000 if (year_raw and len(year_raw) == 2) else (int(year_raw) if year_raw else reference.year)
        if 1 <= day <= 31 and 1 <= month <= 12:
            try:
                dt = datetime(year, month, day)
                if not year_raw and dt.date() < reference.date():
                    dt = datetime(year + 1, month, day)
                ambiguous = (1 <= day <= 12 and 1 <= month <= 12 and day != month)
                return DateParseResult(
                    deadline=_apply_time_rule(dt, text, reference),
                    confidence=0.85 if not ambiguous else 0.72,
                    matched_text=sl.group(0),
                    ambiguous=ambiguous,
                )
            except ValueError:
                pass
    return None


def _parse_weekday_text(text: str, reference: datetime) -> tuple[datetime, str] | None:
    match = _WEEKDAY_RE.search(text)
    if not match:
        return None

    # For English short tokens ensure word boundary on the left
    start = match.start()
    if start > 0 and text[start - 1].isalnum():
        return None

    target_weekday = _WEEKDAYS[match.group("weekday").lower()]
    days_ahead = (target_weekday - reference.weekday()) % 7
    has_next = bool(match.group("next") or match.group("ar_next"))
    # FR-CAP-09: bare weekday naming today means TODAY; "next <weekday>" moves forward
    if has_next and days_ahead == 0:
        days_ahead = 7

    target = reference + timedelta(days=days_ahead)
    return _apply_time_rule(target, text, reference), match.group(0).strip()


def parse_deadline(text: str, reference: datetime | None = None) -> DateParseResult:
    """
    Extract a deadline datetime from free text following SRS v1.2 FR-CAP-08..11.

    Returns deadline=None with confidence=0.0 when no date is found (caller must NOT
    silently default to +7 days on capture drafts).
    """
    reference = reference or datetime.now()
    src = text or ""

    # 1. Explicit ISO (YYYY-MM-DD) or numeric day-first slash dates (DD/MM)
    structured = _parse_iso_or_slash(src, reference)
    if structured is not None:
        return structured

    # 2. Tonight (EN/AR)
    if _TONIGHT_RE.search(src):
        return DateParseResult(
            deadline=_apply_time_rule(reference, src, reference, force_eod=True),
            confidence=0.8,
            matched_text="tonight",
        )

    # 3. Relative EN/AR phrases (day after tomorrow -> tomorrow -> today -> next week)
    for regex, days_offset, label in (
        (_DAY_AFTER_RE, 2, "day after tomorrow"),
        (_TOMORROW_RE, 1, "tomorrow"),
        (_TODAY_RE, 0, "today"),
        (_NEXT_WEEK_RE, 7, "next week"),
    ):
        m = regex.search(src)
        if m:
            target = reference + timedelta(days=days_offset)
            return DateParseResult(
                deadline=_apply_time_rule(target, src, reference),
                confidence=0.88,
                matched_text=m.group(0).strip() or label,
            )

    # 4. Weekday name (EN/AR, today stays today unless 'next')
    wd = _parse_weekday_text(src, reference)
    if wd is not None:
        return DateParseResult(deadline=wd[0], confidence=0.88, matched_text=wd[1])

    # 5. Explicit deadline clause with dateparser fallback
    settings = {**_DATEPARSER_SETTINGS, "RELATIVE_BASE": reference}
    clause_match = _DEADLINE_CLAUSE_RE.search(src)
    if clause_match:
        clause = clause_match.group("clause").strip()
        parsed = _parse_date_text(clause, settings)
        if parsed:
            parsed = _apply_time_rule(parsed, clause, reference)
            return DateParseResult(deadline=parsed, confidence=0.85, matched_text=clause)

    # 6. Full sentence fallback
    parsed = _parse_date_text(src, settings)
    if parsed:
        # Guard against bare numbers like "30 minutes" misfiring as dates
        if re.search(r"\b\d+\s*(?:min|mins|minute|minutes|h|hr|hrs|hour|hours|ساعة|ساعات|دقيقة|دقائق)\b", src, re.IGNORECASE) and not re.search(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|january|february|march|april|june|july|august|september|october|november|december|in\s+\d+\s+day)\b", src, re.IGNORECASE):
            return DateParseResult(deadline=None, confidence=0.0, matched_text=None)
        parsed = _apply_time_rule(parsed, src, reference)
        return DateParseResult(deadline=parsed, confidence=0.55, matched_text=src)

    return DateParseResult(deadline=None, confidence=0.0, matched_text=None)


def _parse_date_text(text: str, settings: dict) -> datetime | None:
    parsed = dateparser.parse(text, settings=settings)
    if parsed:
        return parsed

    normalized = re.sub(r"\b(night|midnight|end of day|eod)\b", "", text, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+", " ", normalized).strip(" ,")
    if normalized and normalized != text:
        return dateparser.parse(normalized, settings=settings)
    return None


def default_deadline(reference: datetime | None = None, days_ahead: int = 7) -> datetime:
    """Legacy helper retained for non-draft internal callers/tests only (never used for capture drafts)."""
    reference = reference or datetime.now()
    return (reference + timedelta(days=days_ahead)).replace(
        hour=23, minute=59, second=59, microsecond=0
    )
