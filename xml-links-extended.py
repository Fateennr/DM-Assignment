import json
import re
import time
import requests
from bs4 import BeautifulSoup
from lxml import etree

# -----------------------------
# CONFIG
# -----------------------------
SITEMAP_URL = "https://www.dhakatribune.com/2025-12-01.xml"  # <-- put your sitemap url
OUT_FILE = f"articles_enriched_{time.strftime('%Y%m%d_%H%M%S')}.json"
ERROR_LOG = "errors.log"

HEADERS = {"User-Agent": "Mozilla/5.0"}
DELAY = 0.8
MAX_ARTICLES = 200  # set None for all, or 2500 later

# Optional features toggles
COMPUTE_TOKEN_COUNT = True
COMPUTE_EMBEDDINGS = True      # optional but recommended
COMPUTE_NER = True             # optional

# Embedding model (good + fast)
EMBED_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
TOKENIZER_NAME = EMBED_MODEL_NAME  # use same tokenizer for consistent token count


# -----------------------------
# OPTIONAL IMPORTS (safe)
# -----------------------------
tokenizer = None
embed_model = None
nlp_en = None
nlp_bn = None

if COMPUTE_TOKEN_COUNT:
    try:
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(TOKENIZER_NAME)
    except Exception as e:
        print(" Tokenizer not available. Install transformers. Disabling token count.")
        COMPUTE_TOKEN_COUNT = False

if COMPUTE_EMBEDDINGS:
    try:
        from sentence_transformers import SentenceTransformer
        embed_model = SentenceTransformer(EMBED_MODEL_NAME)
    except Exception as e:
        print(" Embedding model not available. Install sentence-transformers/torch. Disabling embeddings.")
        COMPUTE_EMBEDDINGS = False

if COMPUTE_NER:
    # English NER
    try:
        import spacy
        nlp_en = spacy.load("en_core_web_sm")
    except Exception:
        print(" spaCy English model not available. Install spacy + en_core_web_sm. English NER will be off.")
        nlp_en = None

    # Bangla NER (Stanza)
    try:
        import stanza
        # Download once (safe to keep; if already downloaded it won't redo)
        stanza.download("bn", verbose=False)
        nlp_bn = stanza.Pipeline("bn", processors="tokenize,ner", use_gpu=False, verbose=False)
    except Exception:
        print(" Stanza Bangla NER not available. Install stanza. Bangla NER will be off.")
        nlp_bn = None

    if nlp_en is None and nlp_bn is None:
        COMPUTE_NER = False


# -----------------------------
# HELPERS
# -----------------------------
def log_error(msg: str):
    with open(ERROR_LOG, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def word_count(text: str) -> int:
    if not text:
        return 0
    return len(re.findall(r"\w+", text, flags=re.UNICODE))


def token_count(text: str) -> int:
    if not text or tokenizer is None:
        return 0
    return len(tokenizer.encode(text, add_special_tokens=True))


def get_embedding(text: str):
    if not text or embed_model is None:
        return None
    # normalize_embeddings=True makes cosine similarity easier later
    vec = embed_model.encode(text, normalize_embeddings=True)
    return vec.tolist()  # JSON serializable


def extract_entities(text: str, lang: str):
    """
    Returns list of {text,label} dicts.
    lang: 'en' or 'bn' (or None)
    """
    if not text or not COMPUTE_NER:
        return []

    if lang == "en" and nlp_en is not None:
        doc = nlp_en(text)
        return [{"text": ent.text, "label": ent.label_} for ent in doc.ents]

    if lang == "bn" and nlp_bn is not None:
        doc = nlp_bn(text)
        ents = []
        for sent in doc.sentences:
            for ent in sent.ents:
                ents.append({"text": ent.text, "label": ent.type})
        return ents

    return []


def normalize_url(url: str) -> str:
    # handle protocol-relative URLs like //www.site.com/...
    if url and url.startswith("//"):
        return "https:" + url
    return url


def parse_news_sitemap(sitemap_url: str):
    """
    Reads a News Sitemap XML and returns list of metadata dicts.
    """
    resp = requests.get(sitemap_url, headers=HEADERS, timeout=30)
    resp.raise_for_status()

    root = etree.fromstring(resp.content)

    ns = {
        "ns": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "news": "http://www.google.com/schemas/sitemap-news/0.9",
    }

    items = []
    for url_elem in root.findall("ns:url", ns):
        loc = url_elem.find("ns:loc", ns)
        lastmod = url_elem.find("ns:lastmod", ns)
        news = url_elem.find("news:news", ns)

        item = {
            "url": normalize_url(loc.text if loc is not None else None),
            "lastmod": lastmod.text if lastmod is not None else None,
            "publication_name": None,
            "language": None,            # usually 'en' or 'bn'
            "publication_date": None,
            "title": None,
            "keywords": None,
        }

        if news is not None:
            item["publication_name"] = news.findtext("news:publication/news:name", namespaces=ns)
            item["language"] = news.findtext("news:publication/news:language", namespaces=ns)
            item["publication_date"] = news.findtext("news:publication_date", namespaces=ns)
            item["title"] = news.findtext("news:title", namespaces=ns)
            item["keywords"] = news.findtext("news:keywords", namespaces=ns)

        items.append(item)

    return items


def scrape_article(url: str):
    """
    Fetch article HTML and extract title/body using common patterns + fallbacks.
    """
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    # Title tries
    title = None
    og = soup.select_one('meta[property="og:title"]')
    if og and og.get("content"):
        title = og["content"].strip()

    if not title:
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)

    # Body tries (generic)
    body_text = None

    # Try schema.org articleBody first
    body_el = soup.select_one('[itemprop="articleBody"]')
    if body_el:
        ps = body_el.find_all("p")
        body_text = "\n".join(p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True))

    # Fallback: common article containers
    if not body_text:
        candidates = [
            "article",
            ".article-content",
            ".post-content",
            ".content",
            ".details",
            ".story",
        ]
        for sel in candidates:
            el = soup.select_one(sel)
            if el:
                ps = el.find_all("p")
                text = "\n".join(p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True))
                if len(text) > 200:  # avoid tiny junk blocks
                    body_text = text
                    break

    # Last fallback: grab all <p> from page (noisy but better than None)
    if not body_text:
        ps = soup.find_all("p")
        joined = "\n".join(p.get_text(" ", strip=True) for p in ps if p.get_text(strip=True))
        body_text = joined if len(joined) > 200 else None

    return title, body_text


# -----------------------------
# MAIN
# -----------------------------
def main():
    sitemap_items = parse_news_sitemap(SITEMAP_URL)
    print(f" Sitemap parsed: {len(sitemap_items)} urls found")

    results = []
    count = 0

    for item in sitemap_items:
        if MAX_ARTICLES is not None and count >= MAX_ARTICLES:
            break

        url = item.get("url")
        if not url:
            continue

        try:
            print(f"Fetching: {url}")
            page_title, body = scrape_article(url)

            # prefer sitemap title if page title missing
            title = page_title or item.get("title")

            full_text = (title or "") + "\n" + (body or "")

            enriched = dict(item)  # copy sitemap metadata
            enriched.update({
                "title": title,
                "body": body,
                "word_count": word_count(full_text),
            })

            if COMPUTE_TOKEN_COUNT:
                enriched["tokens_count"] = token_count(full_text)

            if COMPUTE_EMBEDDINGS:
                # embedding for full text (title+body). You can also do only body if you want.
                enriched["word_embedding"] = get_embedding(full_text)

            if COMPUTE_NER:
                lang = enriched.get("language")
                if lang:
                    lang = lang.lower().strip()
                enriched["named_entities"] = extract_entities(full_text, lang)

            enriched["scraped_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            results.append(enriched)
            count += 1

            time.sleep(DELAY)

        except Exception as e:
            log_error(f"{url}\t{repr(e)}")
            print(f"  ✖ Failed: {e}")

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"\n Done. Saved {len(results)} enriched docs to {OUT_FILE}")
    print(f"Errors (if any) are in: {ERROR_LOG}")


if __name__ == "__main__":
    main()
