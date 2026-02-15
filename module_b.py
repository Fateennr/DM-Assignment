from __future__ import annotations

import re
import regex as reg
from dataclasses import dataclass
from typing import List, Dict, Any, Optional

from langdetect import detect
from rapidfuzz import fuzz

# --- NER ---
import spacy
import stanza

# --- Translation (free, offline) ---
from transformers import MarianMTModel, MarianTokenizer


# =========================
# 1) Language detection
# =========================
BN_RANGE = reg.compile(r"[\p{Bengali}]")

def detect_lang(query: str) -> str:
    """
    Returns: 'bn' or 'en'
    Uses script detection first, then langdetect fallback.
    """
    q = query.strip()
    if not q:
        return "en"

    # If it contains Bengali characters -> Bangla
    if BN_RANGE.search(q):
        return "bn"

    # Fallback to statistical detection
    try:
        lang = detect(q)
        return "bn" if lang in ("bn", "bengali") else "en"
    except Exception:
        return "en"


# =========================
# 2) Normalization
# =========================
def normalize_query(query: str, lang: str) -> str:
    q = query.strip()
    q = re.sub(r"\s+", " ", q)  # collapse whitespace

    # Lowercase only for English (Bangla doesn't have case)
    if lang == "en":
        q = q.lower()

    return q


# =========================
# Translation setup (OPUS-MT)
# =========================
class Translator:
    """
    Free offline translation using OPUS-MT via MarianMT.
    First call downloads model weights once.
    """
    def __init__(self):
        self._models = {}

    def _get_model(self, src: str, tgt: str):
        key = f"{src}->{tgt}"
        if key in self._models:
            return self._models[key]

        if src == "en" and tgt == "bn":
            name = "Helsinki-NLP/opus-mt-en-bn"
        elif src == "bn" and tgt == "en":
            name = "Helsinki-NLP/opus-mt-bn-en"
        else:
            raise ValueError("Only en<->bn supported in this assignment pipeline.")

        tok = MarianTokenizer.from_pretrained(name)
        model = MarianMTModel.from_pretrained(name)
        self._models[key] = (tok, model)
        return tok, model

    def translate(self, text: str, src: str, tgt: str) -> str:
        if not text.strip():
            return text
        tok, model = self._get_model(src, tgt)
        batch = tok([text], return_tensors="pt", padding=True, truncation=True)
        gen = model.generate(**batch, max_length=128)
        out = tok.batch_decode(gen, skip_special_tokens=True)[0]
        return out


translator = Translator()


# =========================
# 4) Query expansion
# =========================
# Very practical expansions (you can extend these with your own domain terms)
EN_SYNONYMS = {
    "election": ["vote", "poll", "ballot"],
    "crime": ["offense", "incident", "case"],
    "education": ["schooling", "study", "learning"],
    "economy": ["finance", "market", "business"],
}

BN_SYNONYMS = {
    "নির্বাচন": ["ভোট", "ভোটগ্রহণ", "পোলিং"],
    "অপরাধ": ["অপকর্ম", "ঘটনা", "মামলা"],
    "শিক্ষা": ["পড়াশোনা", "বিদ্যালয়", "শিক্ষাঙ্গন"],
    "অর্থনীতি": ["অর্থব্যবস্থা", "বাজার", "ব্যবসা"],
}

def simple_expand(query: str, lang: str) -> List[str]:
    """
    Returns list of expanded query variants (including original).
    Keep it lightweight (recommended by assignment).
    """
    variants = [query]

    words = query.split()
    dict_map = EN_SYNONYMS if lang == "en" else BN_SYNONYMS

    # Add 1-hop synonym expansions for any keyword that matches
    for w in words:
        if w in dict_map:
            for syn in dict_map[w][:3]:
                variants.append(query.replace(w, syn))

    # For Bangla, also add a crude transliteration-friendly variant:
    # (useful when docs contain English spellings inside Bangla pages or vice versa)
    if lang == "bn":
        variants.append(bn_to_roman_hint(query))

    return dedupe_keep_order(variants)


def bn_to_roman_hint(text: str) -> str:
    """
    Very rough transliteration hint.
    Not perfect—but helps code-switching and cross-script mismatch.
    You can replace with a real transliteration lib later.
    """
    # minimal map for common chars (extend as needed)
    m = {
        "া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u",
        "ে": "e", "ো": "o", "অ": "o", "আ": "a", "ই": "i", "উ": "u",
        "ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh",
        "চ": "ch", "জ": "j", "ট": "t", "ড": "d",
        "ত": "t", "দ": "d", "ন": "n", "প": "p", "ব": "b",
        "ম": "m", "য": "y", "র": "r", "ল": "l", "শ": "sh",
        "স": "s", "হ": "h", "ং": "ng", "য়": "y",
    }
    out = []
    for ch in text:
        out.append(m.get(ch, ch))
    return "".join(out)


def dedupe_keep_order(items: List[str]) -> List[str]:
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# =========================
# 5) Named Entity Extraction + Mapping
# =========================
# English NER
nlp_en = spacy.load("en_core_web_sm")

try:
    nlp_en = spacy.load("en_core_web_sm")
except:
    nlp_en = None

def extract_named_entities(query: str, lang: str):
    if lang == "en" and nlp_en is not None:
        doc = nlp_en(query)
        return [ent.text for ent in doc.ents]
    else:
        # simple Bangla heuristic
        return extract_bn_entities_simple(query)

def extract_bn_entities_simple(text):
    """
    Simple heuristic:
    Extract capitalized Latin words (code-switch)
    and long Bangla words (>4 chars)
    """
    entities = []

    # English-like proper nouns inside Bangla query
    for word in text.split():
        if word[0].isupper():
            entities.append(word)

    # Bangla words longer than 4 chars
    for word in text.split():
        if len(word) > 4:
            entities.append(word)

    return list(set(entities))


# Simple bilingual NE dictionary (extend as you crawl)
NE_MAP_EN_TO_BN = {
    "bangladesh": "বাংলাদেশ",
    "dhaka": "ঢাকা",
    "sylhet": "সিলেট",
    "netrakona": "নেত্রকোনা",
}
NE_MAP_BN_TO_EN = {v: k.title() for k, v in NE_MAP_EN_TO_BN.items()}

def extract_named_entities(query: str, lang: str) -> List[str]:
    ents = []
    if lang == "en":
        doc = nlp_en(query)
        ents = [e.text for e in doc.ents]
    else:
        doc = nlp_bn(query)
        for sent in doc.sentences:
            for e in sent.ents:
                ents.append(e.text)
    # de-duplicate
    return dedupe_keep_order([e.strip() for e in ents if e.strip()])


def map_named_entities(entities: List[str], src: str, tgt: str) -> Dict[str, str]:
    """
    Maps NE strings across languages using dictionary + fallback.
    Output: {original: mapped}
    """
    mapped = {}
    if src == "en" and tgt == "bn":
        for e in entities:
            key = e.lower()
            if key in NE_MAP_EN_TO_BN:
                mapped[e] = NE_MAP_EN_TO_BN[key]
    elif src == "bn" and tgt == "en":
        for e in entities:
            if e in NE_MAP_BN_TO_EN:
                mapped[e] = NE_MAP_BN_TO_EN[e]
    return mapped


def apply_ne_mapping_to_query(query: str, mapping: Dict[str, str]) -> str:
    """
    Adds mapped NE as extra tokens (doesn't destroy original query).
    Example: "Dhaka election" -> "Dhaka election ঢাকা"
    """
    if not mapping:
        return query
    additions = " ".join(mapping.values())
    return f"{query} {additions}".strip()


# =========================
# Full pipeline output struct
# =========================
@dataclass
class ProcessedQuery:
    original: str
    detected_lang: str
    normalized: str
    translated: Optional[str]
    expansions: List[str]
    named_entities: List[str]
    ne_mapping: Dict[str, str]
    final_queries: List[str]   # what you actually send to retrieval
    debug: Dict[str, Any]


def process_query(query: str, target_lang: str) -> ProcessedQuery:
    """
    query: user input
    target_lang: language of index you want to search ('en' or 'bn')
    Returns a bundle of everything you need for CLIR retrieval.
    """
    src_lang = detect_lang(query)
    norm = normalize_query(query, src_lang)

    # 3) Translation (required) if searching other language index
    translated = None
    if src_lang != target_lang:
        translated = translator.translate(norm, src=src_lang, tgt=target_lang)
    else:
        translated = norm

    # 4) Expansion (recommended)
    expansions = simple_expand(translated, target_lang)

    # 5) NE mapping (recommended)
    # Extract entities from ORIGINAL query (more accurate), map into target language
    ents = extract_named_entities(norm, src_lang)
    mapping = map_named_entities(ents, src=src_lang, tgt=target_lang)

    # Merge NE into each expanded query
    final_queries = [apply_ne_mapping_to_query(qv, mapping) for qv in expansions]

    return ProcessedQuery(
        original=query,
        detected_lang=src_lang,
        normalized=norm,
        translated=translated,
        expansions=expansions,
        named_entities=ents,
        ne_mapping=mapping,
        final_queries=dedupe_keep_order(final_queries),
        debug={
            "src_lang": src_lang,
            "target_lang": target_lang,
            "used_translation": src_lang != target_lang,
        }
    )


# =========================
# Example usage
# =========================
if __name__ == "__main__":
    q1 = "Dhaka election results"
    pq = process_query(q1, target_lang="bn")
    print("\n--- Processed Query ---")
    print("Original:", pq.original)
    print("Detected:", pq.detected_lang)
    print("Normalized:", pq.normalized)
    print("Translated:", pq.translated)
    print("Entities:", pq.named_entities)
    print("NE Map:", pq.ne_mapping)
    print("Final queries:", pq.final_queries)
