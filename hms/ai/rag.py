"""Retrieval-augmented answering over the hospital knowledge base.

Pure-Python BM25 retrieval over Markdown files in `knowledge/` plus documents
added at runtime (`kb_documents` table). Answers are *extractive*: the bot only
returns sentences that exist in the knowledge base and always cites sources,
so it cannot invent policies, prices or medical claims.
An LLM generator can later be plugged in behind `answer()` without changing callers.
"""
import math
import re
from collections import Counter
from pathlib import Path

from .. import db

STOPWORDS = set("""
a an the is are was were be been am do does did of to in on at for from by with and or but if then so as
it its this that these those i you he she we they me my your our their what which who whom how when where
why can could should would will shall may might must have has had not no yes please tell about any some
there here also just than too very hi hello dear want need know
""".split())
HI_STOPWORDS = set("""
है हैं था थी का की के में से को और क्या कब कहां कहाँ मुझे आप यह ये हम पर तक भी एक कितना कितनी कितने कैसे बताइए बताओ
kya hai hain tha ka ki ke mein me se ko aur kab kahan mujhe aap ye hum par tak bhi kitna kitni kitne kaise batao bataiye
chahiye hota hoti hote karna karni
""".split())
AR_STOPWORDS = set("في من على الى إلى عن مع هل ما ماذا كيف متى أين اين هذا هذه ذلك التي الذي هو هي انا أنا نحن هم لكم لي او أو و".split())

SYNONYMS = {
    "timing": "hours", "timings": "hours", "open": "hours", "opening": "hours", "close": "hours", "closing": "hours",
    "visit": "visiting", "visitor": "visiting", "visitors": "visiting",
    "parking": "parking", "park": "parking",
    "insurance": "insurance", "insurer": "insurance", "covered": "insurance", "cover": "insurance",
    "cost": "price", "fee": "price", "fees": "price", "charge": "price", "charges": "price", "prices": "price",
    "pay": "payment", "paying": "payment",
    "location": "address", "located": "address", "where": "address", "directions": "address",
    "doc": "doctor", "physician": "doctor", "doctors": "doctor",
    "report": "records", "reports": "records", "record": "records",
    "covid": "covid", "corona": "covid",
    "eid": "emirates", "id": "emirates",
    # Arabic -> English concept bridge so Arabic questions hit English docs too
    "مواعيد": "hours", "الدوام": "hours", "ساعات": "hours", "زيارة": "visiting", "الزيارة": "visiting",
    "تأمين": "insurance", "التأمين": "insurance", "سعر": "price", "تكلفة": "price", "رسوم": "price",
    "موقف": "parking", "مواقف": "parking", "عنوان": "address", "موقع": "address", "طبيب": "doctor",
    "دكتور": "doctor", "تقارير": "records", "ملف": "records", "دفع": "payment",
    # Hindi / Hinglish -> concept bridge
    "समय": "hours", "टाइम": "hours", "baje": "hours", "samay": "hours", "khulta": "hours", "खुलता": "hours",
    "बीमा": "insurance", "bima": "insurance", "कैशलेस": "insurance", "cashless": "insurance",
    "फीस": "price", "खर्च": "price", "kharcha": "price", "paisa": "price", "rupaye": "price", "रुपये": "price",
    "पार्किंग": "parking", "पता": "address", "kahan": "address",
    "मुलाकात": "visiting", "mulakat": "visiting", "milne": "visiting", "मिलने": "visiting",
    "रिपोर्ट": "records", "जांच": "records", "डॉक्टर": "doctor",
    "आयुष्मान": "ayushman", "आभा": "abha",
}


def _norm_ar(text):
    text = re.sub(r"[ً-ْ]", "", text)
    return re.sub(r"[إأآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")


# Normalise synonym keys exactly like the text so Arabic hamza/ta-marbuta variants match
SYNONYMS = {_norm_ar(k): v for k, v in SYNONYMS.items()}


def _stem(tok):
    if re.fullmatch(r"[a-z]+", tok) and len(tok) > 4:
        for suf in ("ing", "ies", "es", "ed", "s"):
            if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                return tok[: -len(suf)] + ("y" if suf == "ies" else "")
    return tok


_AR_STOP = {_norm_ar(w) for w in AR_STOPWORDS} | HI_STOPWORDS


def tokenize(text):
    text = _norm_ar((text or "").lower())
    # Latin, Arabic letters (no ؟ ، ؛) and Devanagari (no danda ।)
    toks = re.findall(r"[a-z0-9]+|[\u0621-\u064A\u0660-\u0669]+|[\u0900-\u0963\u0966-\u097F]+", text)
    out = []
    for t in toks:
        if t in STOPWORDS or t in _AR_STOP:
            continue
        mapped = SYNONYMS.get(t)
        if mapped:
            out.append(mapped)
        if t.startswith("ال") and len(t) > 3:
            t = t[2:]
        out.append(_stem(t))
    return out


def chunk_markdown(text, source):
    """Split Markdown into chunks at headings; keeps heading as title."""
    chunks, title, buf = [], source, []
    for line in text.splitlines():
        if line.startswith("#"):
            if buf and "".join(buf).strip():
                chunks.append({"title": title, "text": "\n".join(buf).strip(), "source": source})
            title, buf = line.lstrip("#").strip(), []
        else:
            buf.append(line)
    if buf and "".join(buf).strip():
        chunks.append({"title": title, "text": "\n".join(buf).strip(), "source": source})
    return chunks


class KnowledgeBase:
    def __init__(self, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.chunks, self.tfs, self.df, self.avgdl = [], [], Counter(), 1.0

    def build(self, chunks):
        self.chunks = chunks
        self.tfs = []
        self.df = Counter()
        for c in chunks:
            toks = tokenize(c["title"] + " " + c["title"] + " " + c["text"])
            tf = Counter(toks)
            self.tfs.append((tf, len(toks)))
            self.df.update(tf.keys())
        self.avgdl = (sum(n for _, n in self.tfs) / len(self.tfs)) if self.tfs else 1.0
        return self

    def search(self, query, k=3):
        q = tokenize(query)
        n = len(self.chunks)
        scored = []
        for i, (tf, dl) in enumerate(self.tfs):
            s = 0.0
            for term in set(q):
                f = tf.get(term)
                if not f:
                    continue
                idf = math.log(1 + (n - self.df[term] + 0.5) / (self.df[term] + 0.5))
                s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                scored.append((s, i))
        scored.sort(reverse=True)
        return [dict(self.chunks[i], score=round(s, 3)) for s, i in scored[:k]]


def load_chunks(knowledge_dir):
    chunks = []
    p = Path(knowledge_dir)
    if p.exists():
        for f in sorted(p.glob("*.md")):
            chunks.extend(chunk_markdown(f.read_text(encoding="utf-8"), f.stem))
    try:
        for row in db.query("SELECT id, title, content FROM kb_documents"):
            for c in chunk_markdown(f"# {row['title']}\n{row['content']}", f"kb:{row['id']}"):
                chunks.append(c)
    except Exception:  # table may not exist yet during bootstrap
        pass
    return chunks


_cache = {}


def get_kb(knowledge_dir, refresh=False):
    if refresh or knowledge_dir not in _cache:
        _cache[knowledge_dir] = KnowledgeBase().build(load_chunks(knowledge_dir))
    return _cache[knowledge_dir]


def _sentences(text):
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.M)
    parts = re.split(r"(?<=[.!?؟।])\s+|\n+", text)
    return [s.strip() for s in parts if len(s.strip()) > 3]


def answer(question, knowledge_dir, k=3, max_sentences=3):
    kb = get_kb(knowledge_dir)
    hits = kb.search(question, k=k)
    if not hits:
        return {"answer": None, "confidence": 0.0, "sources": []}
    qset = set(tokenize(question))
    best = []
    for rank, h in enumerate(hits):
        title_toks = set(tokenize(h["title"]))  # the section heading says what every sentence is about
        for s in _sentences(h["text"]):
            overlap = len(qset & (set(tokenize(s)) | title_toks))
            if overlap:
                best.append((overlap + h["score"] / 10 - rank * 0.5, s, h))
    best.sort(key=lambda x: -x[0])
    chosen, seen = [], set()
    for _, s, h in best:
        same_section = chosen and (h["source"], h["title"]) == (chosen[0][1]["source"], chosen[0][1]["title"])
        if s not in seen and (not chosen or same_section):
            chosen.append((s, h))
            seen.add(s)
        if len(chosen) >= max_sentences:
            break
    if not chosen:
        chosen = [(_sentences(hits[0]["text"])[0], hits[0])] if _sentences(hits[0]["text"]) else []
    top = hits[0]["score"]
    confidence = round(min(1.0, top / 8.0), 2)
    return {
        "answer": " ".join(s for s, _ in chosen) if chosen else None,
        "confidence": confidence,
        "sources": [{"source": h["source"], "section": h["title"], "score": h["score"]} for h in hits],
    }
