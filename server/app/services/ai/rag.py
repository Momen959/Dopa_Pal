"""Read-only Ask Mode RAG pipeline for ADHD cognitive science & productivity guidance."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Optional

_AR_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670]")
_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF]+")


@dataclass(frozen=True)
class KnowledgeDoc:
    doc_id: str
    title: str
    category: str
    keywords: tuple[str, ...]
    content_en: str
    content_ar: str


ADHD_KNOWLEDGE_CORPUS: tuple[KnowledgeDoc, ...] = (
    KnowledgeDoc(
        doc_id="pinch-nervous-system",
        title="PINCH: Interest-Based Nervous System",
        category="neuroscience",
        keywords=("pinch", "passion", "interest", "novelty", "challenge", "hurry", "motivation", "adhd", "شغف", "اهتمام", "تحفيز", "تركيز"),
        content_en=(
            "ADHD brains run on an interest-based nervous system rather than pure importance. "
            "Connecting a dull obligation to Passion, Interest, Novelty, Challenge, or clean Hurry "
            "(the PINCH model) lowers starting friction dramatically without relying on panic."
        ),
        content_ar=(
            "يعمل دماغ اضطراب فرط الحركة وتشتت الانتباه وفق نظام الاهتمام لا الأهمية فقط. "
            "ربط المهمة بعناصر PINCH (الشغف، الاهتمام، الجِدّة، التحدي، أو الإلحاح الزمني الهادئ) "
            "يقلل مقاومة البدء دون الحاجة للقلق أو الضغط."
        ),
    ),
    KnowledgeDoc(
        doc_id="activation-micro-steps",
        title="Task Initiation & 2-Minute Micro-Steps",
        category="execution",
        keywords=("start", "procrastination", "overwhelmed", "paralysis", "micro", "step", "stuck", "بدء", "تسويف", "تشتت", "ضغط", "خطوة"),
        content_en=(
            "Task paralysis usually happens at the transition into the very first physical action. "
            "Shrink the next action to 10-25 minutes and make step 1 concrete and non-evaluative "
            "(for example: 'Open the document and write 3 messy bullet headings')."
        ),
        content_ar=(
            "يحدث شلل المهام غالباً عند لحظة الانتقال إلى أول حركة فعلية. "
            "قلّص الخطوة الأولى إلى ١٠-٢٥ دقيقة واجعلها ملموسة وبسيطة "
            "(مثل: افتح الملف واكتب ٣ عناوين سريعة دون مراجعة)."
        ),
    ),
    KnowledgeDoc(
        doc_id="time-blindness-pacing",
        title="Time Blindness & Fog-of-War Pacing",
        category="planning",
        keywords=("deadline", "time", "blindness", "schedule", "fog", "pacing", "chunk", "وقت", "موعد", "جدول", "تقسيم"),
        content_en=(
            "Seeing 15 future sub-blocks at once creates cognitive overload and reinforces time blindness. "
            "Fog-of-War pacing spreads 15-45 minute blocks evenly before the deadline while surfacing only "
            "today's active slice and silently absorbing missed days."
        ),
        content_ar=(
            "رؤية عشرات المهام المستقبلية دفعة واحدة تسبب إرهاقاً ذهنياً وتفاقم عمى الوقت. "
            "أسلوب ضباب الحرب (Fog-of-War) يوزع الجلسات (١٥-٤٥ دقيقة) حتى الموعد النهائي ويعرض خطوة اليوم فقط."
        ),
    ),
    KnowledgeDoc(
        doc_id="failure-neutral-recovery",
        title="Failure-Neutral Recovery & Shame Reduction",
        category="wellbeing",
        keywords=("missed", "behind", "guilt", "shame", "late", "streak", "burnout", "reflow", "متأخر", "ذنب", "إرهاق", "فاتني"),
        content_en=(
            "Guilt and red overdue counters trigger avoidance cycles. When a day is missed, redistribute "
            "the remaining blocks calmly across remaining days, keep the streak framing non-punitive, and "
            "restart with the lowest-friction micro-step."
        ),
        content_ar=(
            "الشعور بالذنب وعدادات التأخير الحمراء تزيد التجنب. عند فوات يوم، نعيد توزيع الجلسات المتبقية "
            "بهدوء على الأيام القادمة دون لوم، ونبدأ بأصغر خطوة ممكنة."
        ),
    ),
    KnowledgeDoc(
        doc_id="body-doubling-audio",
        title="Body Doubling & Sensory Soundscapes",
        category="environment",
        keywords=("sound", "noise", "brown", "lofi", "rain", "audio", "focus", "body doubling", "صوت", "ضوضاء", "تركيز", "محيط"),
        content_en=(
            "Predictable sensory anchors like brown noise, steady rain, or gentle lo-fi loops mask erratic "
            "environmental distractions and create a calm container for sustained attention alongside "
            "time-boxed work sprints."
        ),
        content_ar=(
            "المؤثرات الصوتية الثابتة مثل الضوضاء البنية أو صوت المطر تحجب المشتتات المفاجئة "
            "وتهيئ بيئة هادئة تساعد على الاستمرار في جلسات التركيز القصيرة."
        ),
    ),
    KnowledgeDoc(
        doc_id="burnout-shield",
        title="Low-Energy & Burnout Shield Protocol",
        category="energy",
        keywords=("tired", "exhausted", "burnout", "low energy", "shield", "chill", "rest", "تعبان", "مرهق", "طاقة منخفضة", "استراحة"),
        content_en=(
            "When state score drops below 50, reduce density rather than guilt: hide optional bonus tasks, "
            "activate Focus Mode / Burnout Shield, prioritize one low-challenge or high-interest step, "
            "and cap sessions at 15-20 minutes."
        ),
        content_ar=(
            "عند انخفاض مؤشر الطاقة، نقلل كثافة المهام لا قيمتها: نخفي المهام الإضافية، "
            "ونفعّل درع الإرهاق مع مهمة واحدة خفيفة أو محببة لمدة ١٥-٢٠ دقيقة فقط."
        ),
    ),
)


def _normalize_text(text: str) -> str:
    text = _AR_DIACRITICS_RE.sub("", text or "").lower()
    text = (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
    )
    return text


def _tokenize(text: str) -> list[str]:
    norm = _normalize_text(text)
    return [tok for tok in _TOKEN_RE.findall(norm) if len(tok) > 1]


def chunk_documents(docs: tuple[KnowledgeDoc, ...], max_chars: int = 420) -> list[dict[str, Any]]:
    """Split bilingual knowledge documents into retrievable text chunks."""
    chunks: list[dict[str, Any]] = []
    for doc in docs:
        combined = f"{doc.title}\nEN: {doc.content_en}\nAR: {doc.content_ar}"
        chunks.append({
            "doc_id": doc.doc_id,
            "title": doc.title,
            "category": doc.category,
            "keywords": doc.keywords,
            "content_en": doc.content_en,
            "content_ar": doc.content_ar,
            "text": combined[:max_chars * 2],
            "tokens": set(_tokenize(combined + " " + " ".join(doc.keywords))),
        })
    return chunks


class AskRAG:
    """Read-only RAG engine answering ADHD & executive-function questions safely."""

    def __init__(self, docs: tuple[KnowledgeDoc, ...] = ADHD_KNOWLEDGE_CORPUS):
        self._chunks = chunk_documents(docs)
        self._idf = self._compute_idf(self._chunks)

    @staticmethod
    def _compute_idf(chunks: list[dict[str, Any]]) -> dict[str, float]:
        doc_count = max(1, len(chunks))
        df: dict[str, int] = {}
        for ch in chunks:
            for tok in ch["tokens"]:
                df[tok] = df.get(tok, 0) + 1
        return {tok: math.log((doc_count + 1) / (freq + 1)) + 1.0 for tok, freq in df.items()}

    def retrieve(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        """Rank knowledge chunks for a query using IDF overlap and keyword affinity."""
        q_tokens = _tokenize(query)
        q_norm = _normalize_text(query)
        scored: list[tuple[float, dict[str, Any]]] = []

        for chunk in self._chunks:
            score = 0.0
            for tok in q_tokens:
                if tok in chunk["tokens"]:
                    score += self._idf.get(tok, 1.0)
            for kw in chunk["keywords"]:
                if _normalize_text(kw) in q_norm:
                    score += 1.5
            if score > 0:
                scored.append((round(score, 3), chunk))

        if not scored:
            scored = [(0.5, self._chunks[0]), (0.4, self._chunks[1])]
        scored.sort(key=lambda item: item[0], reverse=True)

        return [
            {
                "id": ch["doc_id"],
                "title": ch["title"],
                "category": ch["category"],
                "score": sc,
                "content_en": ch["content_en"],
                "content_ar": ch["content_ar"],
            }
            for sc, ch in scored[: max(1, top_k)]
        ]

    def answer(
        self,
        query: str,
        language: str = "en",
        llm_client: Optional[Any] = None,
        memory_summary: str = "",
    ) -> dict[str, Any]:
        """Generate a grounded read-only Ask Mode answer plus source citations."""
        sources = self.retrieve(query, top_k=3)
        is_ar = (language or "en").lower().startswith("ar") or bool(re.search(r"[\u0600-\u06FF]", query or ""))

        context_lines = [
            f"[{s['title']}] {s['content_ar'] if is_ar else s['content_en']}"
            for s in sources
        ]
        context_block = "\n".join(context_lines)

        if llm_client is not None:
            system_prompt = (
                "You are DopaPal Ask Mode — a read-only, evidence-informed ADHD focus & neuroscience companion. "
                "Do NOT modify tasks or invent tools. Answer warmly using concise bullet points based on the retrieved context.\n"
                f"Respond in {'Arabic' if is_ar else 'English'}.\n\n"
                f"Retrieved Reference Notes:\n{context_block}\n\n"
                f"User Context:\n{memory_summary or 'None'}"
            )
            try:
                reply = llm_client.chat(
                    messages=[{"role": "user", "content": query}],
                    system_prompt=system_prompt,
                    max_tokens=600,
                )
                return {
                    "reply": reply,
                    "sources": [{"id": s["id"], "title": s["title"], "category": s["category"], "score": s["score"]} for s in sources],
                }
            except Exception:
                pass

        # Deterministic grounded response when LLM is off or unreachable
        lead = sources[0]
        second = sources[1] if len(sources) > 1 else None
        if is_ar:
            parts = [f"**{lead['title']}**\n- {lead['content_ar']}"]
            if second:
                parts.append(f"**{second['title']}**\n- {second['content_ar']}")
            reply = "\n\n".join(parts)
        else:
            parts = [f"**{lead['title']}**\n- {lead['content_en']}"]
            if second:
                parts.append(f"**{second['title']}**\n- {second['content_en']}")
            reply = "\n\n".join(parts)

        return {
            "reply": reply,
            "sources": [{"id": s["id"], "title": s["title"], "category": s["category"], "score": s["score"]} for s in sources],
        }
