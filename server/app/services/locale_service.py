"""Authoritative 11-Language Localization, CLDR Pluralization, Review-Gated Coverage & Script Search
(SRS v1.4 FR-LOC-01..11, FR-ONB-16..18, AC-ACC-08..11, AC-PAR-09; Flow 7c Part 3).

Key invariants:
- Single 11-language set identical between server and client (`FR-LOC-01`), ZERO Arabic special-casing:
  ONE grid, ONE English fallback, ONE missing-key logger, ONE lookup path for all 11 languages.
- Coverage and Human Review are reported SEPARATELY:
  * All 11 languages cover 4/4 shipped surfaces (`bubble_lines`, `orb_panel`, `audio_lab`, `server_spoken_lines`).
  * `review_status` is `"reviewed"` ONLY for `en` until the owner reads and signs off each of the other 10
    (`"awaiting_owner_review"`).
  * `is_complete = all_surfaces_covered and review_status == "reviewed"` — machine-translated or unreviewed
    languages are NEVER marked complete even at 4/4 surface coverage.
- All 11 languages share ONE paid cloud TTS provider interface + server-side disk cache (`tts_service.py`).
- RTL direction holds identically for Arabic (`ar`), Persian/Farsi (`fa`), Urdu (`ur`), and Hebrew (`he`).
- CLDR cardinal plural rules (`plural_category`, `translate_plural_server`) never assume English's `n == 1`.
- Missing keys ALWAYS fall back to English — NEVER returning the raw key name — and log once (`FR-LOC-09`).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

from app.services.server_translations import SERVER_DICTIONARIES

logger = logging.getLogger(__name__)


SHIPPED_SURFACES: tuple[str, ...] = (
    "bubble_lines",
    "orb_panel",
    "audio_lab",
    "server_spoken_lines",
)

# All 4 RTL script languages (3 shipped: ar, fa, ur + he verified in bidi helpers/tests)
RTL_SCRIPT_CODES: frozenset[str] = frozenset({"ar", "fa", "ur", "he"})


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    english_name: str
    native_name: str
    direction: str  # "ltr" | "rtl"
    bcp47: str
    tts_voice: str
    first_day_of_week: int  # 0=Sunday, 1=Monday, 6=Saturday
    covered_surfaces: tuple[str, ...]
    review_status: str  # "reviewed" | "awaiting_owner_review"
    authorship: str  # "source_authored" | "egyptian_colloquial_authored" | "translated_awaiting_review"
    spoken_aliases: tuple[str, ...]


# All 11 supported languages — exact parity with `client/src/renderer/i18n/dictionaries/` (FR-LOC-01).
# Every language covers all 4 shipped surfaces; review status is tracked separately so no language
# is marked complete until human review sign-off.
LANGUAGE_SPECS: tuple[LanguageSpec, ...] = (
    LanguageSpec(
        code="ar",
        english_name="Arabic",
        native_name="العربية",
        direction="rtl",
        bcp47="ar-EG",
        tts_voice="ar-EG-SalmaNeural",
        first_day_of_week=6,  # Saturday (Egypt / MENA)
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="egyptian_colloquial_authored",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="reviewed",
        authorship="source_authored",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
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
        covered_surfaces=SHIPPED_SURFACES,
        review_status="awaiting_owner_review",
        authorship="translated_awaiting_review",
        spoken_aliases=("zh", "chinese", "mandarin", "中文", "汉语", "صيني"),
    ),
)

SUPPORTED_LANGUAGE_CODES: tuple[str, ...] = tuple(s.code for s in LANGUAGE_SPECS)
LANGUAGE_SPEC_BY_CODE: dict[str, LanguageSpec] = {s.code: s for s in LANGUAGE_SPECS}
RTL_LANGUAGE_CODES: frozenset[str] = frozenset(s.code for s in LANGUAGE_SPECS if s.direction == "rtl")

# Unified paid cloud TTS + disk cache covers all 11 languages identically (zero Arabic/English gate).
ORB_SPOKEN_LANGUAGES: tuple[str, ...] = SUPPORTED_LANGUAGE_CODES


def text_direction_for_locale(raw_locale: Optional[str]) -> str:
    """Return 'rtl' for Arabic, Persian/Farsi, Urdu, and Hebrew (regardless of region tag), else 'ltr'."""
    if not raw_locale:
        return "ltr"
    base = str(raw_locale).strip().lower().replace("_", "-").split("-")[0].split(";")[0].strip()
    return "rtl" if base in RTL_SCRIPT_CODES else "ltr"


# ── Multilingual Search Normalization (FR-LOC-07, AC-PAR-09; Arabic + Farsi + Urdu + Latin) ──

_ARABIC_SCRIPT_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_ALEF_VARIANTS_RE = re.compile(r"[أإآٱ]")
_YEH_VARIANTS_RE = re.compile(r"[ىئىیے]")
_KAF_VARIANTS_RE = re.compile(r"[ک]")
_HEH_TEH_VARIANTS_RE = re.compile(r"[ةہ]")
_MULTI_SPACE_RE = re.compile(r"\s+")


def normalize_search_text(text: Optional[str]) -> str:
    """Normalize search text uniformly across scripts (Arabic/Farsi/Urdu alef, yeh, kaf, teh marbuta + NFKC)."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).strip().casefold()
    s = _ARABIC_SCRIPT_DIACRITICS_RE.sub("", s)
    s = _ALEF_VARIANTS_RE.sub("ا", s)
    s = _YEH_VARIANTS_RE.sub("ي", s)
    s = _KAF_VARIANTS_RE.sub("ك", s)
    s = _HEH_TEH_VARIANTS_RE.sub("ه", s)
    s = _MULTI_SPACE_RE.sub(" ", s)
    return s


def normalize_arabic_search(text: Optional[str]) -> str:
    """FR-LOC-07 / AC-PAR-09 alias for `normalize_search_text`."""
    return normalize_search_text(text)


def text_matches_normalized_query(haystack: Optional[str], query: Optional[str]) -> bool:
    """Return True if normalized `query` occurs in normalized `haystack` across all scripts."""
    nq = normalize_search_text(query)
    if not nq:
        return True
    nh = normalize_search_text(haystack)
    return nq in nh


# ── CLDR Cardinal Plural Rules (Zero English-Only Assumptions) ───────────


def plural_category(lang: Optional[str], count: int | float) -> str:
    """Return exact CLDR cardinal plural category (`zero|one|two|few|many|other`) for `lang`."""
    code = normalize_locale_code(lang) or "en"
    n = abs(count)
    is_int = float(n).is_integer()
    ni = int(n) if is_int else None

    if code == "ar":
        if ni == 0:
            return "zero"
        if ni == 1:
            return "one"
        if ni == 2:
            return "two"
        if ni is not None:
            mod100 = ni % 100
            if 3 <= mod100 <= 10:
                return "few"
            if 11 <= mod100 <= 99:
                return "many"
        return "other"

    if code in ("fr", "fa", "ur", "hi"):
        # CLDR: 0 and 1 use `one` in French, Persian, Urdu, Hindi
        if n == 0 or n == 1:
            return "one"
        return "other"

    if code in ("tr", "ja", "zh"):
        # CLDR: Turkish, Japanese, Chinese have a single cardinal category (`other`)
        return "other"

    # English, German, Spanish: `one` iff exact 1, else `other`
    return "one" if (ni == 1) else "other"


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


# ── Translation Lookup & Missing-Key Logging (FR-LOC-09, AC-ACC-09) ──────

_LOGGED_MISSING_KEYS: set[tuple[str, str]] = set()


def log_missing_translation_key(lang: str, key: str, surface: str = "server") -> None:
    """FR-LOC-09 / AC-ACC-09: log missing translation key ONCE for translators, never shown to the user."""
    pair = (lang, f"{surface}:{key}")
    if pair not in _LOGGED_MISSING_KEYS:
        _LOGGED_MISSING_KEYS.add(pair)
        logger.info("[i18n-missing-key] lang=%s surface=%s key=%s", lang, surface, key)


def translate_server(lang: Optional[str], key: str, **fmt: Any) -> str:
    """FR-LOC-09 / AC-ACC-09: unified 11-language lookup; falls back to English, NEVER returns raw key."""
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


def translate_plural_server(lang: Optional[str], base_key: str, count: int | float, **fmt: Any) -> str:
    """Resolve CLDR pluralized string for `lang` and `count`, falling back cleanly to `other` then English."""
    code = normalize_locale_code(lang) or "en"
    cat = plural_category(code, count)
    lang_dict = SERVER_DICTIONARIES.get(code, {})
    en_dict = SERVER_DICTIONARIES["en"]

    template = lang_dict.get(f"{base_key}.{cat}") or lang_dict.get(f"{base_key}.other")
    if template is None:
        if code != "en":
            log_missing_translation_key(code, f"{base_key}.{cat}", surface="server_plural")
        en_cat = plural_category("en", count)
        template = en_dict.get(f"{base_key}.{en_cat}") or en_dict.get(f"{base_key}.other")
    if template is None:
        return str(count)
    params = {"count": count, **fmt}
    try:
        return template.format(**params)
    except Exception:
        return template


# ── Picker Ordering, Voice Matching & Review-Separated Coverage (FR-ONB-16..18, FR-LOC-11) ──


def surface_labels_for_language(lang: Optional[str]) -> dict[str, str]:
    code = normalize_locale_code(lang) or "en"
    return {s: translate_server(code, f"surface.{s}") for s in SHIPPED_SURFACES}


def _all_surface_labels_matrix() -> dict[str, dict[str, str]]:
    return {
        s: {code: translate_server(code, f"surface.{s}") for code in SUPPORTED_LANGUAGE_CODES}
        for s in SHIPPED_SURFACES
    }


def serialize_language_entry(spec: LanguageSpec) -> dict[str, Any]:
    uncovered = [s for s in SHIPPED_SURFACES if s not in spec.covered_surfaces]
    all_surfaces_covered = len(uncovered) == 0
    is_reviewed = spec.review_status == "reviewed"
    # Review status is reported SEPARATELY from surface coverage:
    # 4/4 covered + awaiting_owner_review => NOT complete until human review sign-off.
    is_complete = all_surfaces_covered and is_reviewed
    en_base_keys = [k for k in SERVER_DICTIONARIES["en"] if not k.startswith("plural.")]
    server_keys_total = len(en_base_keys)
    server_keys_present = sum(1 for k in en_base_keys if k in SERVER_DICTIONARIES.get(spec.code, {}))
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
        "server_keys_present": server_keys_present,
        "server_keys_total": server_keys_total,
        "covered_surfaces": list(spec.covered_surfaces),
        "covered_surfaces_count": len(spec.covered_surfaces),
        "total_surfaces_count": len(SHIPPED_SURFACES),
        "uncovered_surfaces": uncovered,
        "uncovered_surface_labels": [translate_server("en", f"surface.{s}") for s in uncovered],
        "all_surfaces_covered": all_surfaces_covered,
        "review_status": spec.review_status,
        "authorship": spec.authorship,
        "is_reviewed": is_reviewed,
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
        "surface_labels": _all_surface_labels_matrix(),
        "prompt": {
            "en": translate_server("en", "onboarding.language_question"),
            "ar": translate_server("ar", "onboarding.language_question"),
            "detected_prompt": translate_server(detected, "onboarding.language_question"),
        },
        "languages": ordered,
    }


def match_spoken_language(transcript: Optional[str]) -> Optional[str]:
    """FR-ONB-18 / AC-ACC-08: match a language spoken by name (native script or English)."""
    if not transcript:
        return None
    raw = str(transcript).strip().lower()
    norm = normalize_search_text(raw)
    tokens = set(re.split(r"[\s,.;:!?/،؟]+", raw)) | set(re.split(r"[\s,.;:!?/،؟]+", norm))
    tokens.discard("")

    for spec in LANGUAGE_SPECS:
        for alias in spec.spoken_aliases:
            a_low = alias.lower()
            a_norm = normalize_search_text(a_low)
            if raw == a_low or norm == a_norm or a_low in tokens or a_norm in tokens:
                return spec.code
            if len(a_low) >= 3 and (a_low in raw or (a_norm and a_norm in norm)):
                return spec.code
    return None


def voice_for_language(lang: Optional[str]) -> dict[str, Any]:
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
