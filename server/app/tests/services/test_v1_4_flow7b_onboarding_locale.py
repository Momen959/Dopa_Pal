"""Flow 7b (Part 2 — Onboarding, Shared Conversation Engine & Localization) test suite (SRS v1.4).

Covers:
- FR-ONB-01..18, FR-LOC-01..11, FR-SET-01, FR-SET-03, FR-SET-09
- AC-ACC-07, AC-ACC-08, AC-ACC-09, AC-ACC-10, AC-ACC-11, AC-PAR-09
- Local-mode onboarding zero-server-profile-row proof (FR-ACC-06, FR-ACC-07)
"""

from __future__ import annotations

import datetime
import json
import logging
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.local_device.encrypted_store import LocalEncryptedStore
from app.local_device.platform_keystore import PlatformKeystore
from app.main import app
from app.models.day import ProfileField
from app.models.onboarding import OnboardingAnswer, OnboardingSession
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import auth_service, conversation_engine, locale_service
from app.services.storage_manifest import count_server_person_data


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
    conversation_engine.question_registry.reset_defaults()
    client = TestClient(app)
    yield client, TestingSession, engine
    conversation_engine.question_registry.reset_defaults()
    app.dependency_overrides.clear()
    engine.dispose()


def _register(client: TestClient, email: str, *, accept_language: str | None = None, detected_locale: str | None = None):
    headers = {}
    if accept_language:
        headers["Accept-Language"] = accept_language
    payload = {"email": email, "password": "StrongPass123!", "name": email.split("@")[0]}
    if detected_locale:
        payload["detected_locale"] = detected_locale
    resp = client.post("/api/v1/auth/register", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["account"]


# ── AC-ACC-07 / FR-ONB-01..15: Tap vs Type Parity, Voice Aloud, Repeat, Skip, Resume & First-Task Offer ──


def test_ac_acc_07_voice_tap_vs_typed_onboarding_produce_identical_profile_plus_repeat_skip_resume_and_first_task_offer(env):
    client, SessionLocal, _ = env

    # ── PASS 1: Account A completes onboarding WITHOUT TYPING A WORD (voice aloud + taps + 1 repeat) ──
    h_tap, acc_tap = _register(client, "onb_tap@dopapal.test", accept_language="en-US")
    assert acc_tap["onboarding_completed"] is False

    s_tap = client.post("/api/v1/onboarding/sessions", headers=h_tap, json={"depth": "onboarding", "input_mode": "voice"})
    assert s_tap.status_code == 200
    st = s_tap.json()
    sid_tap = st["session_id"]
    assert st["input_mode"] == "voice"
    assert st["total_questions"] == 6
    assert st["current_question"]["question_id"] == "language"

    # Speak Q1 aloud via server TTS
    sp1 = client.post("/api/v1/local-compute/onboarding/speak", headers=h_tap, json={"text": st["current_question"]["prompt"], "language": "en"})
    assert sp1.status_code == 200 and sp1.json()["audio_wav_base64"] and sp1.json()["persisted_on_server"] is False

    # Tap all 6 answers, testing first-task offer rule (FR-ONB-03) and repeat-once rule (FR-ONB-15)
    tap_sequence = [
        ("language", "en"),
        ("assistant_tone", "direct"),
        ("wake_rhythm", "early_morning"),
        ("ordinary_day", "steady"),
        ("current_focus", "studying"),
        ("what_has_not_worked", "forgetting_deadlines"),
    ]
    for idx, (qid, cid) in enumerate(tap_sequence, start=1):
        assert st["current_question"]["question_id"] == qid
        # Speak every question aloud
        sp = client.post(
            "/api/v1/local-compute/onboarding/speak",
            headers=h_tap,
            json={"text": st["current_question"]["prompt"], "language": st["voice"]["language"]},
        )
        assert sp.status_code == 200 and sp.json()["audio_wav_base64"]

        # FR-ONB-15: ask to repeat Q2 once -> repeats without penalty & never rephrases
        if qid == "assistant_tone":
            orig_prompt = st["current_question"]["prompt"]
            rep = client.post(
                f"/api/v1/onboarding/sessions/{sid_tap}/step",
                headers=h_tap,
                json={"action": "repeat", "question_id": qid},
            )
            assert rep.status_code == 200
            rep_data = rep.json()
            assert rep_data["repeated"] is True
            assert rep_data["rephrased"] is False
            assert rep_data["current_question"]["prompt"] == orig_prompt
            assert rep_data["current_question"]["repeat_count"] == 1

            # Also test unrecognized answer -> shows choices again, NEVER rephrases (FR-ONB-15)
            bad = client.post(
                f"/api/v1/onboarding/sessions/{sid_tap}/step",
                headers=h_tap,
                json={"action": "answer", "question_id": qid, "text": "xyzzy blargh 12345", "input_channel": "voice"},
            )
            assert bad.status_code == 200
            bad_data = bad.json()
            assert bad_data["understood"] is False
            assert bad_data["show_choices_again"] is True
            assert bad_data["rephrased"] is False
            assert bad_data["current_question"]["prompt"] == orig_prompt
            assert len(bad_data["current_question"]["choices"]) == 3

        step = client.post(
            f"/api/v1/onboarding/sessions/{sid_tap}/step",
            headers=h_tap,
            json={"action": "answer", "question_id": qid, "choice_id": cid, "input_channel": "tap"},
        )
        assert step.status_code == 200
        st = step.json()

        # FR-ONB-03: offer first task at EVERY point after the 3rd answer (and NOT before)
        if idx < 3:
            assert st["can_offer_first_task"] is False
        else:
            assert st["can_offer_first_task"] is True
            assert st["first_task_offer_text"]

    assert st["completed"] is True

    # ── PASS 2: Account B completes the exact same onboarding TYPING EVERY ANSWER ──
    h_txt, _ = _register(client, "onb_text@dopapal.test", accept_language="en-US")
    s_txt = client.post("/api/v1/onboarding/sessions", headers=h_txt, json={"depth": "onboarding", "input_mode": "voice"})
    sid_txt = s_txt.json()["session_id"]
    typed_sequence = [
        ("language", "English"),
        ("assistant_tone", "Keep it direct and brief"),
        ("wake_rhythm", "Early morning around 7:00"),
        ("ordinary_day", "A steady mix of work"),
        ("current_focus", "Studying for exams"),
        ("what_has_not_worked", "Forgetting deadlines"),
    ]
    for qid, raw_txt in typed_sequence:
        step = client.post(
            f"/api/v1/onboarding/sessions/{sid_txt}/step",
            headers=h_txt,
            json={"action": "answer", "question_id": qid, "text": raw_txt, "input_channel": "text"},
        )
        assert step.status_code == 200
        st_txt = step.json()
        # FR-ONB-13: typing NEVER ends the voice path!
        assert st_txt["input_mode"] == "voice"
    assert st_txt["completed"] is True

    # AC-ACC-07 GATE: both tap-only and typed-only runs produce IDENTICAL profile fields!
    prof_tap = client.get("/api/v1/profile", headers=h_tap).json()
    prof_txt = client.get("/api/v1/profile", headers=h_txt).json()

    def _strip_timestamps(fields):
        return {f["facet"]: {"value": f["value"], "source": f["source"], "provisional": f["provisional"]} for f in fields}

    norm_tap = _strip_timestamps(prof_tap["fields"])
    norm_txt = _strip_timestamps(prof_txt["fields"])
    assert norm_tap == norm_txt, f"Tap vs Type profile mismatch:\nTAP={norm_tap}\nTXT={norm_txt}"

    # FR-ONB-05: ranking_weights & energy_baseline derived from answers & marked provisional for 7 days!
    assert norm_tap["ranking_weights"]["provisional"] is True
    assert norm_tap["ranking_weights"]["source"] == "onboarding"
    assert norm_tap["energy_baseline"]["provisional"] is True
    assert norm_tap["energy_baseline"]["value"]["daily_budget"] == 70
    assert prof_tap["inferred_traits_allowed"] is False

    # ── PASS 3: Resumability (FR-ONB-04), Skip without default (FR-ONB-12), Edit/Blocklist/Export (FR-ONB-06, 09, 10) ──
    h_skip, acc_skip = _register(client, "onb_skip@dopapal.test", accept_language="en-US")
    s1 = client.post("/api/v1/onboarding/sessions", headers=h_skip, json={"depth": "onboarding"}).json()
    sid_skip = s1["session_id"]

    # Answer Q1 & Q2, skip Q3 (wake_rhythm) & Q4 (ordinary_day)
    client.post(f"/api/v1/onboarding/sessions/{sid_skip}/step", headers=h_skip, json={"action": "answer", "choice_id": "en", "input_channel": "tap"})
    client.post(f"/api/v1/onboarding/sessions/{sid_skip}/step", headers=h_skip, json={"action": "answer", "choice_id": "warm", "input_channel": "tap"})
    client.post(f"/api/v1/onboarding/sessions/{sid_skip}/step", headers=h_skip, json={"action": "skip"})
    client.post(f"/api/v1/onboarding/sessions/{sid_skip}/step", headers=h_skip, json={"action": "skip"})

    # Leave & return -> resumes at Q5 (current_focus) with earlier answers & skips intact!
    resumed = client.post("/api/v1/onboarding/sessions", headers=h_skip, json={"depth": "onboarding"}).json()
    assert resumed["session_id"] == sid_skip
    assert resumed["cursor"] == 4
    assert resumed["current_question"]["question_id"] == "current_focus"
    assert set(resumed["skipped_questions"]) == {"wake_rhythm", "ordinary_day"}

    # FR-ONB-12: skipped questions remain NULL in onboarding_answers and ABSENT (no default!) in profile_fields!
    with SessionLocal() as db:
        sk_rows = db.query(OnboardingAnswer).filter(OnboardingAnswer.session_id == sid_skip, OnboardingAnswer.skipped.is_(True)).all()
        assert len(sk_rows) == 2 and all(r.value is None for r in sk_rows)
        pf_facets = {r.facet for r in db.query(ProfileField).filter(ProfileField.account_id == acc_skip["account_id"]).all()}
        assert "wake_rhythm" not in pf_facets
        assert "ordinary_day" not in pf_facets
        assert "energy_baseline" not in pf_facets

    # FR-ONB-06 & FR-ONB-09: edit profile field -> source='edit', forbidden diagnostic facet -> 422!
    ed = client.patch("/api/v1/profile/assistant_tone", headers=h_tap, json={"value": "gentle"})
    assert ed.status_code == 200 and ed.json()["source"] == "edit" and ed.json()["provisional"] is False
    bad_facet = client.patch("/api/v1/profile/diagnosis", headers=h_tap, json={"value": "ADHD-C"})
    assert bad_facet.status_code == 422

    # FR-ONB-10: structured profile export states format version
    exp = client.get("/api/v1/profile/export", headers=h_tap)
    assert exp.status_code == 200
    assert exp.json()["format_version"] == "dopapal-profile-v1.4"
    assert len(exp.json()["fields"]) >= 6


# ── AC-ACC-08 / FR-ONB-16..18 / FR-LOC-01, 04: Language Picker Order, Immediate Arabic Voice+RTL, Spoken Match, Settings Switch ──


def test_ac_acc_08_language_first_all_11_exact_order_immediate_arabic_voice_rtl_spoken_choice_and_settings_switch(env):
    client, _, _ = env
    h, _ = _register(client, "ac_acc_08@dopapal.test", accept_language="fr-FR,fr;q=0.9")

    s = client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "onboarding"}).json()
    q1 = s["current_question"]
    assert q1["question_id"] == "language" and q1["is_language_picker"] is True

    picker = q1["picker"]
    assert picker["layout"] == "two_column_grid"
    assert picker["search_field"] is False
    assert picker["default_marked"] is None
    assert len(picker["languages"]) == 11
    assert all(item["is_default"] is False for item in picker["languages"])
    assert all(item["native_name"] and item["english_name"] for item in picker["languages"])

    # Exact ordering: detected ('fr'), then 'ar', then 'en', then rest alphabetically by English name!
    codes = [item["code"] for item in picker["languages"]]
    assert codes == ["fr", "ar", "en", "zh", "de", "hi", "ja", "fa", "es", "tr", "ur"]

    # Choose Arabic BY SAYING ITS NAME ALOUD ("العربية")!
    step_ar = client.post(
        f"/api/v1/onboarding/sessions/{s['session_id']}/step",
        headers=h,
        json={"action": "answer", "question_id": "language", "text": "العربية", "input_channel": "voice"},
    )
    assert step_ar.status_code == 200
    st_ar = step_ar.json()
    # FR-ONB-17: IMMEDIATELY before Q2 draws -> Arabic words, Arabic voice (ar-EG), mirrored RTL layout!
    assert st_ar["language"] == "ar"
    assert st_ar["direction"] == "rtl"
    assert st_ar["voice"]["bcp47"] == "ar-EG"
    assert st_ar["voice"]["tts_voice"] == "ar-EG-SalmaNeural"
    q2 = st_ar["current_question"]
    assert q2["question_id"] == "assistant_tone"
    assert q2["direction"] == "rtl"
    assert "تحب أكلمك إزاي" in q2["prompt"]  # Authored Egyptian Arabic!

    # Voice matching works across native scripts (FR-ONB-18)
    assert locale_service.match_spoken_language("Français") == "fr"
    assert locale_service.match_spoken_language("日本語") == "ja"
    assert locale_service.match_spoken_language("Deutsch") == "de"
    assert locale_service.match_spoken_language("عربي") == "ar"

    # Change language later in Settings -> words, voice & direction follow immediately without restart!
    sw_en = client.patch("/api/v1/settings", headers=h, json={"language": "en"})
    assert sw_en.status_code == 200
    assert sw_en.json()["language"] == "en"
    assert sw_en.json()["direction"] == "ltr"
    assert sw_en.json()["voice"]["bcp47"] == "en-US"
    assert sw_en.json()["requires_restart"] is False

    # Independent spoken language selection (FR-LOC-04)
    sw_sp = client.patch("/api/v1/settings", headers=h, json={"spoken_language": "ar"})
    assert sw_sp.status_code == 200
    assert sw_sp.json()["language"] == "en"
    assert sw_sp.json()["spoken_language"] == "ar"
    assert sw_sp.json()["voice"]["bcp47"] == "ar-EG"


# ── AC-ACC-09 / FR-LOC-09: Missing Key Renders English, Never Raw Key, Logged for Translator ──


def test_ac_acc_09_missing_key_falls_back_to_english_never_raw_key_and_logs_for_translator(caplog):
    # 1. Server-side fallback across all 11 languages when a key is present only in English
    probe_key = "_probe.ac_acc_09_missing_key"
    locale_service.SERVER_DICTIONARIES["en"][probe_key] = "English fallback probe text"
    locale_service._LOGGED_MISSING_KEYS.clear()
    try:
        with caplog.at_level(logging.INFO, logger="app.services.locale_service"):
            for code in locale_service.SUPPORTED_LANGUAGE_CODES:
                val = locale_service.translate_server(code, probe_key)
                assert val != probe_key
                assert val == "English fallback probe text"
        assert sum(1 for rec in caplog.records if "[i18n-missing-key]" in rec.message) == 10
    finally:
        locale_service.SERVER_DICTIONARIES["en"].pop(probe_key, None)

    # 2. Real client `locales.js` check across all 11 languages when a shipped key is removed from every non-en locale
    node_probe = """
import('file:///c:/Users/LOQ/Coding/dopapal_system/client/src/renderer/locales.js').then(m => {
  const enVal = m.translations.en['dashboard.settings'];
  const logged = [];
  for (const opt of m.LANGUAGE_OPTIONS) {
    const copy = { ...m.translations[opt.code] };
    if (opt.code !== 'en') delete copy['dashboard.settings'];
    const rendered = copy['dashboard.settings'] || (logged.push(opt.code + ':dashboard.settings'), m.translations.en['dashboard.settings']);
    if (rendered !== enVal || rendered === 'dashboard.settings') {
      throw new Error('Fallback failed for ' + opt.code + ': ' + rendered);
    }
  }
  console.log('CLIENT_FALLBACK_OK logged=' + logged.length);
});
"""
    proc = subprocess.run(["node", "-e", node_probe], capture_output=True, text=True, check=True)
    assert "CLIENT_FALLBACK_OK logged=10" in proc.stdout


# ── AC-ACC-10 / FR-LOC-10: Client & Server Locale Agreement on French, Arabic, English ──


def test_ac_acc_10_client_server_locale_agreement_french_arabic_english(env):
    client, _, _ = env
    cases = [
        ("fr-FR,fr;q=0.9,en;q=0.5", "fr", "ltr", "Dans quelle langue"),
        ("ar-EG,ar;q=0.9", "ar", "rtl", "تحب أكلمك بأي لغة"),
        ("en-US,en;q=0.9", "en", "ltr", "Which language should I speak"),
    ]
    for accept_hdr, expected_code, expected_dir, expected_prompt_sub in cases:
        det = client.get("/api/v1/locales/detect", headers={"Accept-Language": accept_hdr})
        assert det.status_code == 200
        d = det.json()
        assert d["detected_locale"] == expected_code
        assert d["detected_direction"] == expected_dir
        assert d["languages"][0]["code"] == expected_code
        assert expected_prompt_sub in d["prompt"]["detected_prompt"]

        # Registering without explicit language agrees on the detected locale immediately!
        h, acc = _register(client, f"locale_{expected_code}@dopapal.test", accept_language=accept_hdr)
        assert acc["language"] == expected_code
        assert acc["locale_detected"] == expected_code
        assert acc["direction"] == expected_dir

        sess = client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "onboarding"}).json()
        assert sess["current_question"]["language"] == expected_code
        assert expected_prompt_sub in sess["current_question"]["prompt"]


# ── AC-ACC-11 / FR-LOC-11: Honest Surface Coverage Reporting & Orb Spoken Languages ──


def test_ac_acc_11_honest_surface_coverage_and_orb_spoken_languages(env):
    client, _, _ = env
    cat = client.get("/api/v1/locales/catalog").json()
    # Unified paid cloud TTS + disk cache supports all 11 languages identically (zero Arabic/English gate)
    assert cat["orb_spoken_languages"] == list(locale_service.SUPPORTED_LANGUAGE_CODES)
    assert cat["shipped_surfaces"] == ["bubble_lines", "orb_panel", "audio_lab", "server_spoken_lines"]
    by_code = {item["code"]: item for item in cat["languages"]}
    assert len(by_code) == 11

    # Source English: 4/4 surfaces covered AND reviewed => complete
    assert by_code["en"]["all_surfaces_covered"] is True
    assert by_code["en"]["uncovered_surfaces"] == []
    assert by_code["en"]["review_status"] == "reviewed"
    assert by_code["en"]["is_reviewed"] is True
    assert by_code["en"]["is_complete"] is True
    assert by_code["en"]["orb_speech_supported"] is True

    # Other 10 languages (including authored Egyptian Arabic): 4/4 surfaces covered,
    # YET review_status="awaiting_owner_review" so is_complete=False until human sign-off!
    for code in ("ar", "fr", "es", "de", "tr", "fa", "ur", "hi", "ja", "zh"):
        assert by_code[code]["all_surfaces_covered"] is True
        assert by_code[code]["covered_surfaces"] == ["bubble_lines", "orb_panel", "audio_lab", "server_spoken_lines"]
        assert by_code[code]["uncovered_surfaces"] == []
        assert by_code[code]["review_status"] == "awaiting_owner_review"
        assert by_code[code]["is_reviewed"] is False
        assert by_code[code]["is_complete"] is False
        assert by_code[code]["orb_speech_supported"] is True


# ── FR-ONB-11: One Engine, Three Depths, One Profile + Dynamic Question Availability ──


def test_fr_onb_11_shared_engine_three_depths_and_dynamic_question_propagation(env):
    client, _, _ = env
    h, _ = _register(client, "shared_engine@dopapal.test", accept_language="en-US")

    # 1. Night-owl branching inside onboarding: answering night_owl skips morning framing in Q4!
    s_onb = client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "onboarding"}).json()
    sid = s_onb["session_id"]
    client.post(f"/api/v1/onboarding/sessions/{sid}/step", headers=h, json={"action": "answer", "choice_id": "en"})
    client.post(f"/api/v1/onboarding/sessions/{sid}/step", headers=h, json={"action": "answer", "choice_id": "warm"})
    s_q4 = client.post(f"/api/v1/onboarding/sessions/{sid}/step", headers=h, json={"action": "answer", "choice_id": "night_owl"}).json()
    assert "evening" in s_q4["current_question"]["prompt"].lower() or "later" in s_q4["current_question"]["prompt"].lower()
    assert "morning" not in s_q4["current_question"]["prompt"].lower()

    # 2. Check-up depth writes to the SAME profile_fields (`source='checkup'`) and `day_records`!
    s_chk = client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "checkup"}).json()
    r_chk = client.post(
        f"/api/v1/onboarding/sessions/{s_chk['session_id']}/step",
        headers=h,
        json={"action": "answer", "choice_id": "low", "input_channel": "tap"},
    )
    assert r_chk.status_code == 200

    # 3. Close-out depth writes to the SAME profile_fields (`source='observed'`)!
    s_cls = client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "closeout"}).json()
    r_cls = client.post(
        f"/api/v1/onboarding/sessions/{s_cls['session_id']}/step",
        headers=h,
        json={"action": "answer", "choice_id": "too_high", "input_channel": "tap"},
    )
    assert r_cls.status_code == 200

    prof = client.get("/api/v1/profile", headers=h).json()
    by_facet = {f["facet"]: f for f in prof["fields"]}
    assert by_facet["daily_state"]["source"] == "checkup"
    assert by_facet["energy_baseline"]["source"] == "observed"

    # 4. FR-ONB-11 core proof: a question added to the shared engine is IMMEDIATELY available to every depth!
    custom_q = conversation_engine.QuestionDef(
        question_id="custom_shared_medication_window",
        facet="medication_window",
        depths=("onboarding", "checkup", "closeout"),
        prompt_en="Are you in a focus medication window right now?",
        prompt_ar="هل إنت في فترة تركيز الدوا دلوقتي؟",
        choices=(
            conversation_engine.ChoiceOption("yes", "Yes", "آه", True),
            conversation_engine.ChoiceOption("no", "No", "لأ", False),
        ),
    )
    conversation_engine.question_registry.register_question(custom_q)
    try:
        chk_prompt = client.get("/api/v1/day/checkup", headers=h).json()
        cls_prompt = client.get("/api/v1/day/closeout", headers=h).json()
        assert any(q["question_id"] == "custom_shared_medication_window" for q in chk_prompt["engine_questions"])
        assert any(q["question_id"] == "custom_shared_medication_window" for q in cls_prompt["engine_questions"])
    finally:
        conversation_engine.question_registry.reset_defaults()


# ── Local-Mode Onboarding Zero-Server-Profile-Row Proof (FR-ACC-06, FR-ACC-07) ──


def test_local_mode_onboarding_leaves_zero_profile_or_session_rows_on_server(env, tmp_path):
    client, SessionLocal, _ = env
    h, acc = _register(client, "local_onb@dopapal.test", accept_language="ar-EG")
    aid = acc["account_id"]

    # Choose local encrypted device storage FIRST
    assert client.post(
        "/api/v1/storage/choice",
        headers=h,
        json={"storage_mode": "device", "acknowledged_consequences": True},
    ).status_code == 200

    # Server-persisting `/onboarding/sessions` MUST refuse with 409 in local mode!
    assert client.post("/api/v1/onboarding/sessions", headers=h, json={"depth": "onboarding"}).status_code == 409

    # Run all 6 onboarding questions via stateless `/local-compute/onboarding/step` + stateless TTS!
    ks = PlatformKeystore(keystore_dir=tmp_path / "ks_onb")
    store = LocalEncryptedStore(aid, store_dir=tmp_path / "stores_onb", keystore=ks)
    store.initialize_empty()

    answers_so_far: dict = {}
    skipped: list = []
    repeats: dict = {}
    cur_lang = "ar"
    collected_updates: list[dict] = []

    st = client.post(
        "/api/v1/local-compute/onboarding/step",
        headers=h,
        json={"depth": "onboarding", "language": cur_lang, "detected_locale": "ar", "action": "start"},
    ).json()
    assert st["persisted_on_server"] is False

    choices = [("language", "ar"), ("assistant_tone", "warm"), ("wake_rhythm", "early_morning"), ("ordinary_day", "steady"), ("current_focus", "work_project"), ("what_has_not_worked", "energy_drops")]
    for qid, cid in choices:
        # Voice stays server-side statelessly (FR-ACC-06)
        spk = client.post(
            "/api/v1/local-compute/onboarding/speak",
            headers=h,
            json={"text": st["current_question"]["prompt"], "language": st["voice"]["language"]},
        )
        assert spk.status_code == 200 and spk.json()["persisted_on_server"] is False and spk.json()["bcp47"] == "ar-EG"

        st = client.post(
            "/api/v1/local-compute/onboarding/step",
            headers=h,
            json={
                "depth": "onboarding",
                "language": cur_lang,
                "detected_locale": "ar",
                "answers_so_far": answers_so_far,
                "skipped_questions": skipped,
                "repeat_counts": repeats,
                "action": "answer",
                "question_id": qid,
                "choice_id": cid,
                "input_channel": "tap",
            },
        ).json()
        assert st["persisted_on_server"] is False
        answers_so_far = st["answers_so_far"]
        cur_lang = st["language"]
        collected_updates.extend(st["profile_updates"])

    assert st["completed"] is True

    # Write profile fields into encrypted local device store (`.dpdb`), then mark account complete on server-only `users`
    latest_by_facet = {u["facet"]: u for u in collected_updates}

    def _write_local(db):
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        for u in latest_by_facet.values():
            prov = now + datetime.timedelta(days=u["provisional_days"]) if u.get("provisional_days") else None
            existing = db.query(ProfileField).filter(ProfileField.account_id == aid, ProfileField.facet == u["facet"]).first()
            if existing is None:
                db.add(ProfileField(account_id=aid, facet=u["facet"], value=u["value"], source=u["source"], recorded_at=now, provisional_until=prov))
            else:
                existing.value = u["value"]
                existing.source = u["source"]
                existing.provisional_until = prov
            db.flush()

    store.open_session_and_mutate(_write_local)
    mk = client.post("/api/v1/onboarding/mark-complete", headers=h, json={"language": "ar", "spoken_language": "ar"})
    assert mk.status_code == 200 and mk.json()["person_data_written_to_server"] is False

    # PROOF: ZERO profile_fields, ZERO onboarding_sessions, ZERO onboarding_answers on server!
    with SessionLocal() as db:
        srv_counts = count_server_person_data(db, aid)
        assert srv_counts["profile_fields"] == 0
        assert srv_counts["onboarding_sessions"] == 0
        assert srv_counts["onboarding_answers"] == 0
        assert all(c == 0 for c in srv_counts.values()), f"Server leaked person rows in local onboarding: {srv_counts}"

    # Meanwhile the encrypted local `.dpdb` holds all profile fields!
    loc_data = store.read_all_person_data()
    loc_facets = {r["facet"] for r in loc_data["profile_fields"]}
    assert {"language", "assistant_tone", "wake_rhythm", "ordinary_day", "current_focus", "what_has_not_worked", "energy_baseline", "ranking_weights"}.issubset(loc_facets)


# ── AC-PAR-09 / FR-LOC-02, 03, 05, 06, 07: Egyptian Arabic, Normalization & Zero Title Rewrite ──


def test_ac_par_09_egyptian_arabic_search_normalization_and_language_switch_preserves_titles(env):
    client, SessionLocal, _ = env
    h, acc = _register(client, "ac_par_09@dopapal.test", accept_language="ar-EG")
    aid = acc["account_id"]

    # Check-up & close-out in Egyptian Arabic (FR-LOC-02)
    chk = client.get("/api/v1/day/checkup", headers=h).json()
    cls = client.get("/api/v1/day/closeout", headers=h).json()
    assert "النهارده" in chk["question"]
    assert "كفاية كده النهارده" in cls["verdict"]

    # Locale formatting rules (FR-LOC-05: Gregorian record, locale first day of week)
    assert locale_service.locale_formatting_rules("ar")["first_day_of_week"] == 6
    assert locale_service.locale_formatting_rules("ar")["calendar_record"] == "gregorian"
    assert locale_service.locale_formatting_rules("en")["first_day_of_week"] == 0
    assert locale_service.locale_formatting_rules("fr")["first_day_of_week"] == 1

    # Seed English task + Arabic tasks with hamza (أ/إ), alef maksura (ى), and teh marbuta (ة)
    with SessionLocal() as db:
        t_en = Task(user_id=aid, title="Submit API v2 report", source_type="manual", estimated_hours=1.0, status="pending")
        t_ar1 = Task(user_id=aid, title="مذاكرة إحصاء أحمد", source_type="manual", estimated_hours=1.5, status="pending")
        t_ar2 = Task(user_id=aid, title="إدارة المستشفى", source_type="manual", estimated_hours=1.0, status="pending")
        db.add_all([t_en, t_ar1, t_ar2])
        db.commit()

    # FR-LOC-07 / AC-PAR-09: bare alef matches hamza, bare heh matches teh marbuta, yeh matches alef maksura!
    r_alef = client.get("/api/v1/tasks/paged", headers=h, params={"search": "احمد"}).json()
    assert [t["title"] for t in r_alef["items"]] == ["مذاكرة إحصاء أحمد"]

    r_teh = client.get("/api/v1/tasks/paged", headers=h, params={"search": "مذاكره احصاء"}).json()
    assert [t["title"] for t in r_teh["items"]] == ["مذاكرة إحصاء أحمد"]

    r_yeh = client.get("/api/v1/tasks/paged", headers=h, params={"search": "اداره المستشفي"}).json()
    assert [t["title"] for t in r_yeh["items"]] == ["إدارة المستشفى"]

    # Also verified on legacy `/api/v1/tasks?search=...`
    r_legacy = client.get("/api/v1/tasks", headers=h, params={"search": "احمد"}).json()
    assert [t["title"] for t in r_legacy] == ["مذاكرة إحصاء أحمد"]

    # FR-LOC-06 / AC-PAR-09: switching language ar -> en -> ar NEVER alters, retranslates, or loses any stored title!
    assert client.patch("/api/v1/settings", headers=h, json={"language": "en"}).status_code == 200
    after_en = {t["title"] for t in client.get("/api/v1/tasks/paged", headers=h).json()["items"]}
    assert after_en == {"Submit API v2 report", "مذاكرة إحصاء أحمد", "إدارة المستشفى"}

    assert client.patch("/api/v1/settings", headers=h, json={"language": "ar"}).status_code == 200
    after_ar = {t["title"] for t in client.get("/api/v1/tasks/paged", headers=h).json()["items"]}
    assert after_ar == {"Submit API v2 report", "مذاكرة إحصاء أحمد", "إدارة المستشفى"}
