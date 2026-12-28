"""Authoritative Localization, Egyptian Arabic, Coverage Reporting & Search Normalization Service
(SRS v1.4 FR-LOC-01..11, FR-ONB-16..18, AC-ACC-08..11, AC-PAR-09).

Key invariants:
- Single 11-language set identical between server and client (`FR-LOC-01`).
- Exact onboarding picker order (`FR-ONB-16`, `AC-ACC-08`):
  detected system locale first -> Arabic (`ar`) -> English (`en`) -> remaining alphabetically by English name;
  two columns, no search field, nothing marked as default.
- Honest coverage reporting across the four named shipped surfaces (`FR-LOC-11`, `AC-ACC-11`):
  `bubble_lines`, `orb_panel`, `audio_lab`, `server_spoken_lines`, plus `orb_spoken_languages = ["ar", "en"]`.
  No language is marked complete while any shipped surface still renders English.
- Missing keys ALWAYS fall back to English — NEVER returning the raw key name — and log once for translators (`FR-LOC-09`, `AC-ACC-09`).
- Egyptian Arabic (`ar`) copy is authored natively rather than machine-translated from English (`FR-LOC-02`).
- Arabic search normalizes alef (`أ إ آ ٱ` -> `ا`), yeh (`ى` -> `ي`), teh marbuta (`ة` -> `ه`), and strips tashkeel/tatweel (`FR-LOC-07`, `AC-PAR-09`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)


SHIPPED_SURFACES: tuple[str, ...] = (
    "bubble_lines",
    "orb_panel",
    "audio_lab",
    "server_spoken_lines",
)

SURFACE_LABELS: dict[str, dict[str, str]] = {
    "bubble_lines": {
        "en": "Floating bubble lines",
        "ar": "رسائل الفقاعة العائمة",
    },
    "orb_panel": {
        "en": "Focus Orb panel",
        "ar": "لوحة Focus Orb",
    },
    "audio_lab": {
        "en": "Audio Lab",
        "ar": "معمل الصوت (Audio Lab)",
    },
    "server_spoken_lines": {
        "en": "Server-generated spoken lines",
        "ar": "الردود الصوتية من السيرفر",
    },
}

# FR-LOC-04 & FR-LOC-11: speech/TTS & Orb voice currently ship in Arabic (Egyptian) and English only.
ORB_SPOKEN_LANGUAGES: tuple[str, ...] = ("ar", "en")


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    english_name: str
    native_name: str
    direction: str  # "ltr" | "rtl"
    bcp47: str
    tts_voice: str
    first_day_of_week: int  # 0=Sunday, 1=Monday, 6=Saturday
    dashboard_keys_present: int
    dashboard_keys_total: int
    covered_surfaces: tuple[str, ...]
    spoken_aliases: tuple[str, ...]


# All 11 supported languages — exact parity with `client/src/renderer/locales.js` (FR-LOC-01).
# Surface coverage is honest:
# - `en` covers all 4 shipped surfaces -> `is_complete = True`.
# - `ar` has authored Egyptian Arabic for `server_spoken_lines` (onboarding, check-up, close-out,
#   orb lines, system messages) + 78/78 settings/dashboard keys, while `bubble_lines`, `orb_panel`,
#   and `audio_lab` still contain English UI strings -> `is_complete = False`.
# - The other 9 languages carry 78/78 settings/dashboard keys only -> 0/4 shipped surfaces covered.
LANGUAGE_SPECS: tuple[LanguageSpec, ...] = (
    LanguageSpec(
        code="ar",
        english_name="Arabic",
        native_name="العربية",
        direction="rtl",
        bcp47="ar-EG",
        tts_voice="ar-EG-SalmaNeural",
        first_day_of_week=6,  # Saturday (Egypt / MENA)
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=("server_spoken_lines",),
        spoken_aliases=("ar", "arabic", "العربية", "العربيه", "عربي", "عربى", "مصري", "مصرى", "بالعربي", "بالعربية"),
    ),
    LanguageSpec(
        code="en",
        english_name="English",
        native_name="English",
        direction="ltr",
        bcp47="en-US",
        tts_voice="en-US-JennyNeural",
        first_day_of_week=0,  # Sunday
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=SHIPPED_SURFACES,
        spoken_aliases=("en", "english", "انجليزي", "إنجليزي", "انجليزى"),
    ),
    LanguageSpec(
        code="fr",
        english_name="French",
        native_name="Français",
        direction="ltr",
        bcp47="fr-FR",
        tts_voice="fr-FR-DeniseNeural",
        first_day_of_week=1,  # Monday
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("fr", "french", "français", "francais", "فرنساوي", "فرنسي"),
    ),
    LanguageSpec(
        code="es",
        english_name="Spanish",
        native_name="Español",
        direction="ltr",
        bcp47="es-ES",
        tts_voice="es-ES-ElviraNeural",
        first_day_of_week=1,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("es", "spanish", "español", "espanol", "اسباني", "إسباني"),
    ),
    LanguageSpec(
        code="de",
        english_name="German",
        native_name="Deutsch",
        direction="ltr",
        bcp47="de-DE",
        tts_voice="de-DE-KatjaNeural",
        first_day_of_week=1,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("de", "german", "deutsch", "الماني", "ألماني"),
    ),
    LanguageSpec(
        code="tr",
        english_name="Turkish",
        native_name="Türkçe",
        direction="ltr",
        bcp47="tr-TR",
        tts_voice="tr-TR-EmelNeural",
        first_day_of_week=1,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("tr", "turkish", "türkçe", "turkce", "تركي"),
    ),
    LanguageSpec(
        code="fa",
        english_name="Persian",
        native_name="فارسی",
        direction="rtl",
        bcp47="fa-IR",
        tts_voice="fa-IR-DilaraNeural",
        first_day_of_week=6,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("fa", "persian", "farsi", "فارسی", "فارسي"),
    ),
    LanguageSpec(
        code="ur",
        english_name="Urdu",
        native_name="اردو",
        direction="rtl",
        bcp47="ur-PK",
        tts_voice="ur-PK-UzmaNeural",
        first_day_of_week=1,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("ur", "urdu", "اردو", "أردو"),
    ),
    LanguageSpec(
        code="hi",
        english_name="Hindi",
        native_name="हिन्दी",
        direction="ltr",
        bcp47="hi-IN",
        tts_voice="hi-IN-SwaraNeural",
        first_day_of_week=0,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("hi", "hindi", "हिन्दी", "हिंदी", "هندي"),
    ),
    LanguageSpec(
        code="ja",
        english_name="Japanese",
        native_name="日本語",
        direction="ltr",
        bcp47="ja-JP",
        tts_voice="ja-JP-NanamiNeural",
        first_day_of_week=0,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("ja", "japanese", "日本語", "にほんご", "ياباني"),
    ),
    LanguageSpec(
        code="zh",
        english_name="Chinese",
        native_name="中文",
        direction="ltr",
        bcp47="zh-CN",
        tts_voice="zh-CN-XiaoxiaoNeural",
        first_day_of_week=1,
        dashboard_keys_present=78,
        dashboard_keys_total=78,
        covered_surfaces=(),
        spoken_aliases=("zh", "chinese", "mandarin", "中文", "汉语", "صيني"),
    ),
)

SUPPORTED_LANGUAGE_CODES: tuple[str, ...] = tuple(s.code for s in LANGUAGE_SPECS)
LANGUAGE_SPEC_BY_CODE: dict[str, LanguageSpec] = {s.code: s for s in LANGUAGE_SPECS}
RTL_LANGUAGE_CODES: frozenset[str] = frozenset(s.code for s in LANGUAGE_SPECS if s.direction == "rtl")


# ── Arabic Search Normalization (FR-LOC-07, AC-PAR-09) ───────────────────

_ARABIC_TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_ARABIC_ALEF_RE = re.compile(r"[أإآٱ]")
_ARABIC_YEH_RE = re.compile(r"[ىئ]")
_ARABIC_TEH_MARBUTA_RE = re.compile(r"ة")
_MULTI_SPACE_RE = re.compile(r"\s+")


def normalize_arabic_search(text: Optional[str]) -> str:
    """FR-LOC-07 / AC-PAR-09: normalize alef, yeh, teh marbuta, tashkeel & tatweel for Arabic search."""
    if not text:
        return ""
    s = str(text).strip().lower()
    s = _ARABIC_TASHKEEL_RE.sub("", s)
    s = _ARABIC_ALEF_RE.sub("ا", s)
    s = _ARABIC_YEH_RE.sub("ي", s)
    s = _ARABIC_TEH_MARBUTA_RE.sub("ه", s)
    s = _MULTI_SPACE_RE.sub(" ", s)
    return s


def text_matches_normalized_query(haystack: Optional[str], query: Optional[str]) -> bool:
    """Return True if normalized `query` occurs in normalized `haystack` (supports Arabic + Latin)."""
    nq = normalize_arabic_search(query)
    if not nq:
        return True
    nh = normalize_arabic_search(haystack)
    return nq in nh


# ── System Locale Detection & Agreement (FR-LOC-10, AC-ACC-10) ───────────


def normalize_locale_code(raw: Optional[str]) -> Optional[str]:
    """Normalize a BCP-47 tag (e.g. 'fr-FR', 'ar_EG', 'zh-Hans') to one of our 11 codes, or None."""
    if not raw:
        return None
    cleaned = str(raw).strip().lower().replace("_", "-")
    base = cleaned.split("-")[0].split(";")[0].strip()
    return base if base in LANGUAGE_SPEC_BY_CODE else None


def detect_locale_from_accept_language(
    accept_language: Optional[str] = None,
    explicit_locale: Optional[str] = None,
) -> str:
    """FR-LOC-10 / AC-ACC-10: agree on the detected system locale from explicit tag or Accept-Language header."""
    if explicit_locale:
        norm = normalize_locale_code(explicit_locale)
        if norm:
            return norm

    if accept_language:
        # Parse RFC 9110 Accept-Language weights, e.g. "fr-FR,fr;q=0.9,en-US;q=0.8"
        weighted: list[tuple[float, int, str]] = []
        for idx, part in enumerate(str(accept_language).split(",")):
            pieces = [p.strip() for p in part.split(";") if p.strip()]
            if not pieces:
                continue
            tag = pieces[0]
            q = 1.0
            for param in pieces[1:]:
                if param.lower().startswith("q="):
                    try:
                        q = float(param[2:])
                    except ValueError:
                        q = 0.0
            norm = normalize_locale_code(tag)
            if norm:
                weighted.append((q, -idx, norm))
        if weighted:
            weighted.sort(reverse=True)
            return weighted[0][2]

    return "en"


# ── Picker Ordering, Voice Matching & Honest Coverage (FR-ONB-16..18, FR-LOC-11) ──


def serialize_language_entry(spec: LanguageSpec) -> dict[str, Any]:
    uncovered = [s for s in SHIPPED_SURFACES if s not in spec.covered_surfaces]
    is_complete = len(uncovered) == 0 and spec.dashboard_keys_present >= spec.dashboard_keys_total
    return {
        "code": spec.code,
        "english_name": spec.english_name,
        "native_name": spec.native_name,
        "direction": spec.direction,
        "bcp47": spec.bcp47,
        "tts_voice": spec.tts_voice,
        "first_day_of_week": spec.first_day_of_week,
        "calendar_record": "gregorian",
        "orb_speech_supported": spec.code in ORB_SPOKEN_LANGUAGES,
        "dashboard_keys_present": spec.dashboard_keys_present,
        "dashboard_keys_total": spec.dashboard_keys_total,
        "covered_surfaces": list(spec.covered_surfaces),
        "uncovered_surfaces": uncovered,
        "uncovered_surface_labels": [SURFACE_LABELS[s]["en"] for s in uncovered],
        "uncovered_surface_labels_ar": [SURFACE_LABELS[s]["ar"] for s in uncovered],
        "is_complete": is_complete,
        "is_default": False,  # FR-ONB-16: NO language is ever marked as the default!
    }


def order_languages_for_picker(detected_locale: Optional[str]) -> list[dict[str, Any]]:
    """FR-ONB-16 / AC-ACC-08: detected system locale first, then Arabic, then English, then rest alphabetically."""
    detected = normalize_locale_code(detected_locale) or "en"
    priority: list[str] = []
    for code in (detected, "ar", "en"):
        if code in LANGUAGE_SPEC_BY_CODE and code not in priority:
            priority.append(code)

    head = [serialize_language_entry(LANGUAGE_SPEC_BY_CODE[c]) for c in priority]
    rest = [
        serialize_language_entry(s)
        for s in sorted(
            (s for s in LANGUAGE_SPECS if s.code not in priority),
            key=lambda s: s.english_name.lower(),
        )
    ]
    return head + rest


def get_language_picker_payload(detected_locale: Optional[str] = None) -> dict[str, Any]:
    """Complete FR-ONB-16..18 / FR-LOC-11 picker contract for onboarding and Settings."""
    detected = normalize_locale_code(detected_locale) or "en"
    ordered = order_languages_for_picker(detected)
    return {
        "detected_locale": detected,
        "detected_direction": LANGUAGE_SPEC_BY_CODE[detected].direction,
        "layout": "two_column_grid",
        "search_field": False,
        "default_marked": None,
        "orb_spoken_languages": list(ORB_SPOKEN_LANGUAGES),
        "shipped_surfaces": list(SHIPPED_SURFACES),
        "surface_labels": SURFACE_LABELS,
        "prompt": {
            "en": "Which language should I speak?",
            "ar": "تحب أكلمك بأي لغة؟",
            "detected_prompt": translate_server(detected, "onboarding.language_question"),
        },
        "languages": ordered,
    }


def match_spoken_language(transcript: Optional[str]) -> Optional[str]:
    """FR-ONB-18 / AC-ACC-08: match a language spoken by name (native script or English)."""
    if not transcript:
        return None
    raw = str(transcript).strip().lower()
    norm_ar = normalize_arabic_search(raw)
    tokens = set(re.split(r"[\s,.;:!?/،؟]+", raw)) | set(re.split(r"[\s,.;:!?/،؟]+", norm_ar))
    tokens.discard("")

    for spec in LANGUAGE_SPECS:
        for alias in spec.spoken_aliases:
            a_low = alias.lower()
            a_norm = normalize_arabic_search(a_low)
            if raw == a_low or norm_ar == a_norm or a_low in tokens or a_norm in tokens:
                return spec.code
            if len(a_low) >= 3 and (a_low in raw or (a_norm and a_norm in norm_ar)):
                return spec.code
    return None


def voice_for_language(lang: Optional[str]) -> dict[str, str]:
    """Return TTS voice, BCP-47 speech locale, and text direction for `lang` (FR-ONB-17, FR-LOC-04)."""
    code = normalize_locale_code(lang) or "en"
    spec = LANGUAGE_SPEC_BY_CODE[code]
    return {
        "language": spec.code,
        "bcp47": spec.bcp47,
        "tts_voice": spec.tts_voice,
        "direction": spec.direction,
        "orb_speech_supported": spec.code in ORB_SPOKEN_LANGUAGES,
    }


def locale_formatting_rules(lang: Optional[str]) -> dict[str, Any]:
    """FR-LOC-05: locale formatting metadata (dates, times, numbers, first day of week, Gregorian record)."""
    code = normalize_locale_code(lang) or "en"
    spec = LANGUAGE_SPEC_BY_CODE[code]
    return {
        "language": spec.code,
        "bcp47": spec.bcp47,
        "direction": spec.direction,
        "first_day_of_week": spec.first_day_of_week,
        "first_day_name": {0: "Sunday", 1: "Monday", 6: "Saturday"}[spec.first_day_of_week],
        "calendar_record": "gregorian",
    }


# ── Authored Server Strings (English + Native Egyptian Arabic, FR-LOC-02 & FR-LOC-09) ──

_LOGGED_MISSING_KEYS: set[tuple[str, str]] = set()

SERVER_DICTIONARIES: dict[str, dict[str, str]] = {
    "en": {
        "onboarding.language_question": "Which language should I speak?",
        "onboarding.first_task_offer": "You have answered enough to start. Want to add your first task now, or answer one more question?",
        "onboarding.not_understood": "I did not catch that — pick one of the choices below, or type it in your own words.",
        "onboarding.completed": "Your profile is ready (marked provisional for your first 7 days). Here is your day.",
        "checkup.open_prompt": "How is your energy feeling today?",
        "checkup.done_low": "Got it — keeping today light so nothing feels heavy. Your energy budget is set to {balance}.",
        "checkup.done_medium": "Steady day ahead. Your energy budget is set to {balance}.",
        "checkup.done_high": "Good energy today. Your energy budget is set to {balance}.",
        "closeout.open_prompt": "Let's wrap up today. How did the plan feel against your real energy?",
        "closeout.accepted": "Today is closed cleanly. Anything left rolls to tomorrow with no guilt.",
        "orb.session_started": "Session started on {title}. Take it one step at a time.",
        "orb.session_paused": "Session paused. Ready when you are.",
        "orb.session_resumed": "Back in focus on {title}.",
        "orb.step_completed": "Step done. Nice steady work.",
        "orb.session_ended": "Session wrapped up.",
        "orb.checkup_prompt": "Quick morning check-up: how is your energy today — low, medium, or high?",
    },
    # Authored natively in Egyptian colloquial Arabic (Cairo register — warm, direct, friend-like; FR-LOC-02)
    "ar": {
        "onboarding.language_question": "تحب أكلمك بأي لغة؟",
        "onboarding.first_task_offer": "كده بقى عندي فكرة كويسة نبدأ بيها. تحب نضيف أول مهمة دلوقتي، ولا نكمل سؤال كمان؟",
        "onboarding.not_understood": "مسمعتش ده بوضوح — اختار واحدة من الاختيارات اللي قدامك، أو اكتبهالي بكلامك.",
        "onboarding.completed": "ملفك جاهز (ومؤقت لأول 7 أيام لحد ما نتعود على يومك). يلا نشوف يومك.",
        "checkup.open_prompt": "طاقتك عاملة إيه النهارده؟",
        "checkup.done_low": "تمام — هنخلي اليوم خفيف ومن غير ضغط. ميزانية طاقتك النهارده {balance}.",
        "checkup.done_medium": "يوم متوازن ورايق. ميزانية طاقتك النهارده {balance}.",
        "checkup.done_high": "طاقة حلوة النهارده. ميزانية طاقتك {balance}.",
        "closeout.open_prompt": "يلا نقفل اليوم على خير. الخطة كانت مناسبة لطاقتك النهارده؟",
        "closeout.accepted": "اليوم اتقفل تمام. أي حاجة متبقية اتنقلت لبكرة من غير أي لوم.",
        "orb.session_started": "بدأنا جلسة {title}. خدها خطوة خطوة.",
        "orb.session_paused": "وقفنا شوية. جاهز أول ما ترجع.",
        "orb.session_resumed": "رجعنا نكمل {title}.",
        "orb.step_completed": "الخطوة خلصت. شغل هادي وجميل.",
        "orb.session_ended": "الجلسة خلصت على خير.",
        "orb.checkup_prompt": "سؤال سريع للصبح: طاقتك النهارده قليلة ولا متوسطة ولا عالية؟",
    },
    "fr": {
        "onboarding.language_question": "Dans quelle langue dois-je vous parler ?",
    },
    "es": {
        "onboarding.language_question": "¿En qué idioma debo hablarte?",
    },
    "de": {
        "onboarding.language_question": "Welche Sprache soll ich sprechen?",
    },
    "tr": {
        "onboarding.language_question": "Hangi dilde konuşmalıyım?",
    },
    "fa": {
        "onboarding.language_question": "به چه زبانی با شما صحبت کنم؟",
    },
    "ur": {
        "onboarding.language_question": "مجھے کس زبان میں بات کرنی چاہیے؟",
    },
    "hi": {
        "onboarding.language_question": "मुझे किस भाषा में बात करनी चाहिए?",
    },
    "ja": {
        "onboarding.language_question": "どの言語でお話ししましょうか？",
    },
    "zh": {
        "onboarding.language_question": "我应该用哪种语言和你交流？",
    },
}


def log_missing_translation_key(lang: str, key: str, surface: str = "server") -> None:
    """FR-LOC-09 / AC-ACC-09: log missing translation key ONCE for translators, never shown to the user."""
    pair = (lang, f"{surface}:{key}")
    if pair not in _LOGGED_MISSING_KEYS:
        _LOGGED_MISSING_KEYS.add(pair)
        logger.info("[i18n-missing-key] lang=%s surface=%s key=%s", lang, surface, key)


def translate_server(lang: Optional[str], key: str, **fmt: Any) -> str:
    """FR-LOC-09 / AC-ACC-09: look up `key` in `lang`, ALWAYS falling back to English (never raw key)."""
    code = normalize_locale_code(lang) or "en"
    en_dict = SERVER_DICTIONARIES["en"]
    lang_dict = SERVER_DICTIONARIES.get(code, {})
    template = lang_dict.get(key)
    if template is None:
        if code != "en":
            log_missing_translation_key(code, key, surface="server")
        template = en_dict.get(key)
    if template is None:
        log_missing_translation_key(code, key, surface="server_missing_en")
        return ""
    try:
        return template.format(**fmt) if fmt else template
    except Exception:
        return template
