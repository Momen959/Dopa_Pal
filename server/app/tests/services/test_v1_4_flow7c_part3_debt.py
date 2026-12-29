"""Flow 7c (Part 3 — Clear the Debt) verification suite (SRS v1.4).

Proves all five Part 3 deliverables and all four localization traps:
- Deliverable 0: Zero hardcoded plaintext secrets in tracked compose/config files.
- Deliverable 1: Scheduled encrypted backup wiring + honest active-language backup notice (NFR-ENC-04).
- Deliverable 2: Reconciled ERD Table 31 counts (18 server-only + 44 person-data = 62) with no redundant side PDF.
- Deliverable 3: All 11 languages across all 4 shipped surfaces, ZERO Arabic special-casing,
  coverage separated from human review, paid cloud TTS + disk cache + recording drop-in (ZERO edge-tts),
  and all 4 localization traps:
    Trap 1 — RTL holds identically across Arabic (`ar`), Persian (`fa`), Urdu (`ur`), and Hebrew (`he`).
    Trap 2 — CLDR plural rules (Arabic 6 forms, French 0/1=one, Turkish/Japanese/Chinese other, etc.) on server & client.
    Trap 3 — Text expansion anti-clipping for German (`de`), Turkish (`tr`), and Urdu (`ur`) in narrow CSS components.
    Trap 4 — Audio Lab is instrumental-only; spoken audio uses paid `TTSProvider` + `TTSDiskCache` + `RecordedAudioProvider`.
- Deliverable 4: `docs/SPEC_DECISIONS_AND_FOLLOWUPS.md` records the exact owner orb/local-mode decisions honestly.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.services import auth_service, locale_service, tts_service
from app.services.server_translations import SERVER_DICTIONARIES


REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    auth_service.login_throttle.reset()
    client = TestClient(app)
    yield client, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def _register(client: TestClient, email: str, accept_language: str = "en-US"):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPass123!", "name": email.split("@")[0]},
        headers={"Accept-Language": accept_language},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["account"]


# ── Deliverable 3 / Trap 4: Paid Cloud TTS + Disk Cache + Human Recording Drop-In (ZERO edge-tts) ──


def test_paid_tts_provider_disk_cache_recorded_dropin_and_zero_edge_tts(tmp_path):
    # 1. Static check: ZERO edge-tts references across server code and dependency manifests
    for rel in ("server/pyproject.toml", "server/requirements.txt", "server/requirements-dev.txt"):
        p = REPO_ROOT / rel
        if p.exists():
            txt = p.read_text(encoding="utf-8", errors="ignore").lower()
            assert "edge-tts" not in txt and "edge_tts" not in txt, f"Found forbidden edge-tts in {rel}"

    for py_file in (REPO_ROOT / "server" / "app").rglob("*.py"):
        if "tests" in py_file.parts:
            continue
        txt = py_file.read_text(encoding="utf-8", errors="ignore")
        assert "import edge_tts" not in txt and "from edge_tts" not in txt, f"Forbidden import in {py_file}"

    # 2. Paid cloud TTS provider behind `TTSProvider` + deterministic disk cache:
    #    calling twice with identical text+language invokes the provider ONCE and serves the 2nd call from disk!
    class CountingCloudProvider(tts_service.TTSProvider):
        provider_name = "counting_cloud_paid"

        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        async def synthesize_wav(
            self,
            *,
            text: str,
            language: str,
            bcp47: str,
            voice_name: str,
            script_key: Optional[str] = None,
        ) -> Optional[bytes]:
            self.calls.append((language, bcp47, voice_name))
            return tts_service.synthesize_cue_wav("wake_blip")

    provider = CountingCloudProvider()
    cache_dir = tmp_path / "tts_cache"
    rec_dir = tmp_path / "tts_recorded"

    r1 = asyncio.run(
        tts_service.synthesize_speech_wav(
            "صباح الخير، عندك كام طاقة النهارده؟",
            language="ar",
            provider_override=provider,
            cache_dir_override=cache_dir,
            recorded_dir_override=rec_dir,
        )
    )
    assert r1["engine"] == "counting_cloud_paid"
    assert r1["cached"] is False
    assert r1["language"] == "ar"
    assert r1["bcp47"] == "ar-EG"
    assert len(provider.calls) == 1
    assert (cache_dir / f"{r1['cache_key']}.wav").is_file()

    # Second identical call MUST hit disk cache without calling the paid API again
    r2 = asyncio.run(
        tts_service.synthesize_speech_wav(
            "صباح الخير، عندك كام طاقة النهارده؟",
            language="ar",
            provider_override=provider,
            cache_dir_override=cache_dir,
            recorded_dir_override=rec_dir,
        )
    )
    assert r2["cached"] is True
    assert r2["engine"] == "counting_cloud_paid"
    assert r2["audio_wav_base64"] == r1["audio_wav_base64"]
    assert len(provider.calls) == 1

    # 3. Human recording drop-in (`RecordedAudioProvider`) overrides cloud synthesis when file is present
    (rec_dir / "de").mkdir(parents=True, exist_ok=True)
    studio_wav = tts_service.synthesize_cue_wav("arcade_fanfare")
    (rec_dir / "de" / "onboarding.q1.wav").write_bytes(studio_wav)

    r3 = asyncio.run(
        tts_service.synthesize_speech_wav(
            "Welche Sprache soll ich sprechen?",
            language="de",
            script_key="onboarding.q1",
            provider_override=provider,
            cache_dir_override=cache_dir,
            recorded_dir_override=rec_dir,
        )
    )
    assert r3["engine"] == "recorded"
    assert r3["cached"] is True
    assert len(provider.calls) == 1  # paid cloud API never called when human recording exists!


# ── Deliverable 3: All 11 Languages Parity, Coverage vs Review Separation & Zero Arabic Special-Casing ──


def test_all_11_languages_server_and_client_parity_and_zero_arabic_special_casing(env):
    client, _ = env

    # 1. Server dictionary parity: all 11 languages have 100% of non-plural `en` keys
    #    AND every required CLDR plural category for each plural noun!
    en_base_keys = {k for k in SERVER_DICTIONARIES["en"].keys() if not k.startswith("plural.")}
    assert len(en_base_keys) >= 60
    required_plurals_by_lang = {
        "ar": ("zero", "one", "two", "few", "many", "other"),
        "tr": ("other",),
        "ja": ("other",),
        "zh": ("other",),
    }
    for code in locale_service.SUPPORTED_LANGUAGE_CODES:
        missing = sorted(en_base_keys - set(SERVER_DICTIONARIES[code].keys()))
        assert not missing, f"Server dictionary '{code}' missing base keys: {missing}"
        cats = required_plurals_by_lang.get(code, ("one", "other"))
        for noun in ("tasks", "blocks", "minutes"):
            for cat in cats:
                pk = f"plural.{noun}.{cat}"
                assert pk in SERVER_DICTIONARIES[code], f"Server dictionary '{code}' missing CLDR plural '{pk}'"

    # 2. Live check-up & close-out work uniformly in ALL 11 languages (not just ar/en!)
    sample_expectations = {
        "ar": ("النهارده", "كفاية كده النهارده"),
        "en": ("Morning.", "enough today"),
        "fr": ("Bonjour", "fait assez"),
        "es": ("Buenos días", "suficiente hoy"),
        "de": ("Guten Morgen", "genug getan"),
        "tr": ("Günaydın", "yeterince"),
        "fa": ("صبح بخیر", "اندازه کافی"),
        "ur": ("صبح بخیر", "کافی کام"),
        "hi": ("सुप्रभात", "काफ़ी किया"),
        "ja": ("おはようございます", "十分"),
        "zh": ("早安", "做得够好了"),
    }
    for code, (chk_sub, cls_sub) in sample_expectations.items():
        h, _ = _register(client, f"lang_{code}@dopapal.test", accept_language=code)
        chk = client.get("/api/v1/day/checkup", headers=h).json()
        cls = client.get("/api/v1/day/closeout", headers=h).json()
        assert chk_sub in chk["question"], f"Unexpected checkup prompt for {code}: {chk['question']}"
        assert cls_sub in cls["verdict"], f"Unexpected closeout verdict for {code}: {cls['verdict']}"

    # 3. Static scan: ZERO UI Arabic special-casing across backend services & frontend components
    for svc_name in ("day_service.py", "orb_service.py", "storage_service.py", "conversation_engine.py"):
        txt = (REPO_ROOT / "server" / "app" / "services" / svc_name).read_text(encoding="utf-8")
        assert not re.search(r"\bis_ar\b", txt), f"Found is_ar branch in {svc_name}"
        assert '== "ar"' not in txt and "== 'ar'" not in txt, f"Found == 'ar' branch in {svc_name}"

    for jsx in (REPO_ROOT / "client" / "src" / "renderer" / "components").rglob("*.jsx"):
        txt = jsx.read_text(encoding="utf-8")
        assert "=== 'ar'" not in txt and '!== \'ar\'' not in txt and '=== "ar"' not in txt, (
            f"Found Arabic special-case branch in {jsx.relative_to(REPO_ROOT)}"
        )

    # 4. Client 11-language dictionary parity + review-separated catalog verified in Node
    node_script = r"""
import { translations, LANGUAGE_OPTIONS } from './client/src/renderer/locales.js';
import { orderLanguagesForPicker } from './client/src/renderer/i18n/localeCatalog.js';

const enBase = Object.keys(translations.en).filter(k => !k.startsWith('plural.'));
const missing = {};
for (const opt of LANGUAGE_OPTIONS) {
  const dict = translations[opt.code] || {};
  const m = enBase.filter(k => !dict[k]);
  if (m.length) missing[opt.code] = m.length;
}
const ordered = orderLanguagesForPicker('de');
console.log(JSON.stringify({
  languageCount: LANGUAGE_OPTIONS.length,
  enBaseCount: enBase.length,
  missing,
  deFirst: ordered[0].code,
  enComplete: ordered.find(o => o.code === 'en').isComplete,
  arComplete: ordered.find(o => o.code === 'ar').isComplete,
  arCovered: ordered.find(o => o.code === 'ar').allSurfacesCovered,
  arReviewStatus: ordered.find(o => o.code === 'ar').reviewStatus,
  deReviewStatus: ordered.find(o => o.code === 'de').reviewStatus,
}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout.strip())
    assert data["languageCount"] == 11
    assert data["enBaseCount"] >= 650
    assert data["missing"] == {}
    assert data["deFirst"] == "de"
    assert data["enComplete"] is True
    assert data["arCovered"] is True
    assert data["arReviewStatus"] == "awaiting_owner_review"
    assert data["arComplete"] is False
    assert data["deReviewStatus"] == "awaiting_owner_review"


# ── Trap 1: RTL Holds Identically for Arabic, Farsi, Urdu AND Hebrew ──


def test_trap1_rtl_holds_for_ar_fa_ur_and_he_with_zero_lang_ar_css():
    # Server helper
    for rtl_tag in ("ar", "ar-EG", "fa", "fa-IR", "ur", "ur-PK", "he", "he-IL"):
        assert locale_service.text_direction_for_locale(rtl_tag) == "rtl", f"Expected rtl for {rtl_tag}"
    for ltr_tag in ("en", "en-US", "fr", "es", "de", "tr", "hi", "ja", "zh"):
        assert locale_service.text_direction_for_locale(ltr_tag) == "ltr", f"Expected ltr for {ltr_tag}"

    # Client helper in Node
    node_rtl = r"""
import { textDirectionForLocale } from './client/src/renderer/i18n/localeCatalog.js';
const tags = ['ar', 'ar-EG', 'fa', 'fa-IR', 'ur', 'ur-PK', 'he', 'he-IL', 'en', 'de', 'tr', 'ja', 'zh'];
console.log(JSON.stringify(Object.fromEntries(tags.map(t => [t, textDirectionForLocale(t)]))));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_rtl],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    dirs = json.loads(proc.stdout.strip())
    for t in ("ar", "ar-EG", "fa", "fa-IR", "ur", "ur-PK", "he", "he-IL"):
        assert dirs[t] == "rtl"
    for t in ("en", "de", "tr", "ja", "zh"):
        assert dirs[t] == "ltr"

    # CSS scan: ZERO `[lang="ar"]` selectors anywhere, AND `unicode-bidi: plaintext` present globally
    css_files = list((REPO_ROOT / "client" / "src" / "renderer").rglob("*.css"))
    found_bidi = False
    for css in css_files:
        txt = css.read_text(encoding="utf-8", errors="ignore")
        assert '[lang="ar"]' not in txt and "[lang='ar']" not in txt, f"Arabic-only CSS rule in {css}"
        if "unicode-bidi: plaintext" in txt:
            found_bidi = True
    assert found_bidi is True


# ── Trap 2: CLDR Cardinal Plural Rules on Both Server and Client ──


def test_trap2_cldr_plural_rules_server_and_client():
    # Server: Arabic 6 forms (zero, one, two, few, many, other)
    assert locale_service.plural_category("ar", 0) == "zero"
    assert locale_service.plural_category("ar", 1) == "one"
    assert locale_service.plural_category("ar", 2) == "two"
    assert locale_service.plural_category("ar", 3) == "few"
    assert locale_service.plural_category("ar", 11) == "many"
    assert locale_service.plural_category("ar", 100) == "other"

    assert locale_service.translate_plural_server("ar", "plural.tasks", 0) == "مافيش مهام"
    assert locale_service.translate_plural_server("ar", "plural.tasks", 1) == "مهمة واحدة"
    assert locale_service.translate_plural_server("ar", "plural.tasks", 2) == "مهمتين"
    assert locale_service.translate_plural_server("ar", "plural.tasks", 5) == "5 مهام"
    assert locale_service.translate_plural_server("ar", "plural.tasks", 15) == "15 مهمة"

    # Server: French 0 & 1 -> one, 2 -> other
    assert locale_service.plural_category("fr", 0) == "one"
    assert locale_service.plural_category("fr", 1) == "one"
    assert locale_service.plural_category("fr", 2) == "other"
    assert locale_service.translate_plural_server("fr", "plural.tasks", 0) == "0 tâche"
    assert locale_service.translate_plural_server("fr", "plural.tasks", 2) == "2 tâches"

    # Server: Turkish, Japanese, Chinese -> always `other`
    for lang in ("tr", "ja", "zh"):
        for n in (0, 1, 2, 5):
            assert locale_service.plural_category(lang, n) == "other"

    # Client (`Intl.PluralRules` via `formatPluralForLang` in Node)
    node_plurals = r"""
import { formatPluralForLang, selectPluralCategory } from './client/src/renderer/i18n/localeCatalog.js';
console.log(JSON.stringify({
  ar0: [selectPluralCategory('ar', 0), formatPluralForLang('ar', 'plural.tasks', 0)],
  ar1: [selectPluralCategory('ar', 1), formatPluralForLang('ar', 'plural.tasks', 1)],
  ar2: [selectPluralCategory('ar', 2), formatPluralForLang('ar', 'plural.tasks', 2)],
  ar3: [selectPluralCategory('ar', 3), formatPluralForLang('ar', 'plural.tasks', 3)],
  ar11: [selectPluralCategory('ar', 11), formatPluralForLang('ar', 'plural.tasks', 11)],
  ar100: [selectPluralCategory('ar', 100), formatPluralForLang('ar', 'plural.tasks', 100)],
  fr0: [selectPluralCategory('fr', 0), formatPluralForLang('fr', 'plural.tasks', 0)],
  fr2: [selectPluralCategory('fr', 2), formatPluralForLang('fr', 'plural.tasks', 2)],
  de1: [selectPluralCategory('de', 1), formatPluralForLang('de', 'plural.tasks', 1)],
  de2: [selectPluralCategory('de', 2), formatPluralForLang('de', 'plural.tasks', 2)],
  tr1: [selectPluralCategory('tr', 1), formatPluralForLang('tr', 'plural.tasks', 1)],
  tr5: [selectPluralCategory('tr', 5), formatPluralForLang('tr', 'plural.tasks', 5)],
  ja3: [selectPluralCategory('ja', 3), formatPluralForLang('ja', 'plural.tasks', 3)],
  zh3: [selectPluralCategory('zh', 3), formatPluralForLang('zh', 'plural.tasks', 3)],
}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_plurals],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["ar0"][0] == "zero" and "مافيش" in out["ar0"][1]
    assert out["ar1"][0] == "one"
    assert out["ar2"][0] == "two" and "مهمتين" in out["ar2"][1]
    assert out["ar3"][0] == "few" and "مهام" in out["ar3"][1]
    assert out["ar11"][0] == "many" and "مهمة" in out["ar11"][1]
    assert out["ar100"][0] == "other"
    assert out["fr0"] == ["one", "0 tâche"]
    assert out["fr2"] == ["other", "2 tâches"]
    assert out["de1"] == ["one", "1 Aufgabe"]
    assert out["de2"] == ["other", "2 Aufgaben"]
    assert out["tr1"][1] == "1 görev" and out["tr5"][1] == "5 görev"
    assert out["ja3"][1] == "3件のタスク"
    assert out["zh3"][1] == "3 个任务"


# ── Trap 3: German, Turkish & Urdu Text Expansion Anti-Clipping Audit ──


def test_trap3_german_turkish_urdu_expansion_and_narrow_css_wrap_guards():
    # Measure expansion ratios in `de`, `tr`, `ur` vs `en`
    node_exp = r"""
import { translations } from './client/src/renderer/locales.js';
const out = {};
for (const lang of ['de', 'tr', 'ur']) {
  let maxKey = '', maxLen = 0, enLen = 0;
  for (const [k, v] of Object.entries(translations[lang])) {
    if (k.startsWith('plural.')) continue;
    if (v.length > maxLen) { maxLen = v.length; maxKey = k; enLen = (translations.en[k] || '').length; }
  }
  out[lang] = { maxKey, maxLen, enLen };
}
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_exp],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    exp = json.loads(proc.stdout.strip())
    for lang in ("de", "tr", "ur"):
        assert exp[lang]["maxLen"] > 40

    # Verify narrow UI controls allow text wrapping instead of clipping with `white-space: nowrap`
    bubble_css = (REPO_ROOT / "client/src/renderer/components/Bubble/Bubble.css").read_text(encoding="utf-8")
    b_action_block = re.search(r"(?m)^\.b-action\s*\{[^}]+\}", bubble_css).group(0)
    assert "white-space: normal" in b_action_block and "overflow-wrap: anywhere" in b_action_block

    orb_css = (REPO_ROOT / "client/src/renderer/components/FocusOrb/FocusOrb.css").read_text(encoding="utf-8")
    assert ".orb-controls-grid > button" in orb_css and "overflow-wrap: anywhere" in orb_css

    dash_css = (REPO_ROOT / "client/src/renderer/components/Dashboard/Dashboard.css").read_text(encoding="utf-8")
    chip_block = re.search(r"\.ai-suggestion-chip\s*\{[^}]+\}", dash_css).group(0)
    assert "white-space: normal" in chip_block and "overflow-wrap: anywhere" in chip_block

    set_css = (REPO_ROOT / "client/src/renderer/components/Settings/Settings.css").read_text(encoding="utf-8")
    assert "overflow-wrap: anywhere" in set_css


# ── Deliverables 0, 1, 2 & 4: Honest Backup Notice, Secret Hygiene, ERD Reconciliation & Spec Decisions ──


def test_deliverables_0_1_2_4_backup_honesty_secrets_erd_and_owner_decisions(env, monkeypatch):
    from app.core.config import settings

    client, _ = env

    # Deliverable 0: Zero hardcoded plaintext dev secrets in compose/config
    compose_txt = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "supersecretjwtkey" not in compose_txt
    assert "dopapal_password" not in compose_txt
    assert "db-backup:" in compose_txt
    assert "BACKUP_AUTOMATED_ACTIVE" in compose_txt

    cfg_txt = (REPO_ROOT / "server/app/core/config.py").read_text(encoding="utf-8")
    assert "supersecretjwtkey" not in cfg_txt
    assert "dopapal_password" not in cfg_txt

    # Deliverable 1: Honest backup notice reflects live scheduled encrypted backups when enabled in Docker
    # (and honestly reports inactive outside Docker!) across active languages with zero Arabic special-casing
    h_ar, _ = _register(client, "backup_ar@dopapal.test", accept_language="ar-EG")
    h_de, _ = _register(client, "backup_de@dopapal.test", accept_language="de-DE")

    monkeypatch.setattr(settings, "BACKUP_AUTOMATED_ACTIVE", False)
    ov_inactive = client.get("/api/v1/storage/overview", headers=h_ar).json()["backup_honesty_notice"]
    assert ov_inactive["automated_backups_active"] is False
    assert "بره Docker" in ov_inactive["text"]

    monkeypatch.setattr(settings, "BACKUP_AUTOMATED_ACTIVE", True)
    ov_ar = client.get("/api/v1/storage/overview", headers=h_ar).json()
    notice_ar = ov_ar["backup_honesty_notice"]
    assert notice_ar["automated_backups_active"] is True
    assert notice_ar["retention_days"] == 30
    assert "نسخة احتياطية تلقائية مشفّرة يومياً" in notice_ar["text"]
    assert "نسخة احتياطية تلقائية مشفّرة يومياً" in notice_ar["ar"]
    assert "مفيش نسخة احتياطية تلقائية" not in notice_ar["ar"]

    ov_de = client.get("/api/v1/storage/overview", headers=h_de).json()
    assert "täglich geplante verschlüsselte Backups" in ov_de["backup_honesty_notice"]["text"]

    # Deliverable 2: Redundant side PDF removed; markdown source reflects reconciled 18 + 44 = 62 split
    assert not (REPO_ROOT / "docs/ERD_TABLE_31_RECONCILED_v1.4.pdf").exists()
    erd_md = (REPO_ROOT / "docs/ERD_TABLE_31_STORAGE_PLACEMENT.md").read_text(encoding="utf-8")
    assert "18" in erd_md and "44" in erd_md and "62" in erd_md

    # Deliverable 4: Spec decisions accurately record owner's Bluetooth roadmap & read-only orb cache
    spec_md = (REPO_ROOT / "docs/SPEC_DECISIONS_AND_FOLLOWUPS.md").read_text(encoding="utf-8")
    assert "Bluetooth" in spec_md
    assert "desk companion" in spec_md.lower()
    assert "read-only cache" in spec_md.lower()
    assert "queued intent" in spec_md.lower()
    assert "announce its age" in spec_md.lower()
    assert "No hybrid" in spec_md or "no hybrid" in spec_md.lower()
    assert "Option A — Owner-confirmed product decision" not in spec_md
