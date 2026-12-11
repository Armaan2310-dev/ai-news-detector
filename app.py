"""Flask application for the AI news detector."""

import base64
import binascii
import io
import logging
import os
import pickle
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytesseract
import requests
from flask import Flask, jsonify, render_template, request
from PIL import Image, UnidentifiedImageError


BASE_DIR = Path(__file__).resolve().parent
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_TEXT_LENGTH = 20_000
NEWS_API_URL = "https://newsapi.org/v2/everything"
FACT_CHECK_API_URL = "https://factchecktools.googleapis.com/v1alpha1/claims:search"
TOKEN_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
NAME_PHRASE_RE = re.compile(r"\b[A-Z][A-Za-z0-9’'-]*(?:\s+[A-Z][A-Za-z0-9’'-]*){1,3}\b")
FACT_CHECK_CUE_RE = re.compile(
    r"\b(fact[ -]?check(?:ed|ing)?|debunk(?:ed|s)?|false claim|misleading claim|"
    r"not true|no evidence|fabricat(?:ed|ion))\b",
    re.IGNORECASE,
)
STOP_WORDS = set("""
 a about after again against all also am an and any are as at be because been before being
 between both but by can could did do does doing down during each few for from further had
 has have having he her here hers him his how i if in into is it its itself just me more most
 my nor of on once only or other our out over own same she should so some such than that the
 their them then there these they this those through to too under until up us very was we were
 what when where which while who whom why will with would you your
""".split())

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.logger.setLevel(logging.INFO)

# On Windows, allow a local Tesseract installation to be configured without
# hard-coding a machine-specific path in the source.
if os.name == "nt" and os.getenv("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]


def load_artifact(filename):
    path = BASE_DIR / filename
    if not path.is_file():
        raise RuntimeError(f"Required model artifact is missing: {filename}")
    # These pickle files are executable Python serialization. Only load model
    # artifacts that are part of this trusted application repository.
    with path.open("rb") as artifact:
        return pickle.load(artifact)


try:
    model = load_artifact("model.pkl")
    vectorizer = load_artifact("vectorizer.pkl")
except Exception:
    # NewsAPI is the required primary check. The old classifier is only shown
    # as a secondary estimate, so a missing/corrupt model must not disable it.
    app.logger.exception("Optional classifier artifacts could not be loaded")
    model = vectorizer = None


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


def extract_image_text(image_value):
    if not image_value:
        return ""
    if not isinstance(image_value, str):
        raise ValueError("The image must be sent as a base64 data URL.")

    encoded = image_value.split(",", 1)[-1]
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("The uploaded image data is invalid.") from exc
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Upload an image smaller than 5 MB.")

    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.verify()
        with Image.open(io.BytesIO(image_bytes)) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError("The image is too large to process.")
            return pytesseract.image_to_string(image.convert("RGB")).strip()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a supported image.") from exc
    except pytesseract.TesseractNotFoundError as exc:
        raise RuntimeError("OCR is unavailable because Tesseract is not installed.") from exc


class NewsAPIError(Exception):
    """Raised when a mandatory NewsAPI search cannot be completed."""


def _normalized_tokens(text):
    normalized = unicodedata.normalize("NFKC", text or "")
    return [(match.group(), match.group().lower().replace("’", "'")) for match in TOKEN_RE.finditer(normalized)]


def claim_terms(text, limit=8):
    """Keep a small set of distinctive words instead of querying with a full article."""
    token_rows = _normalized_tokens(text)
    counts = Counter(normalized for _, normalized in token_rows)
    first_position = {}
    original_form = {}
    for index, (original, normalized) in enumerate(token_rows):
        first_position.setdefault(normalized, index)
        original_form.setdefault(normalized, original)

    scores = {}
    for word, count in counts.items():
        if word in STOP_WORDS or (len(word) < 3 and not word.isdigit()):
            continue
        score = 1 + min(len(word), 14) / 14
        score += min(max(count - 1, 0), 2) * 0.55
        if original_form[word][:1].isupper():
            score += 0.35
        if any(character.isdigit() for character in word):
            score += 0.25
        scores[word] = score

    ranked = sorted(scores, key=lambda word: (-scores[word], first_position[word]))[:limit]
    return sorted(ranked, key=lambda word: first_position[word])


def build_search_query(text, terms=None):
    """Anchor the search on a name or topic and allow wording to vary."""
    terms = terms or claim_terms(text)
    if not terms:
        return unicodedata.normalize("NFKC", text or "").strip()[:300]

    phrases = []
    for match in NAME_PHRASE_RE.finditer(unicodedata.normalize("NFKC", text or "")):
        phrase = " ".join(match.group(0).split())
        phrase_words = [word.lower().replace("’", "'") for word in TOKEN_RE.findall(phrase)]
        if phrase_words and phrase_words[0] in {"the", "a", "an"}:
            phrase = " ".join(phrase.split()[1:])
            phrase_words = phrase_words[1:]
        if len(phrase_words) >= 2 and phrase_words[0] not in STOP_WORDS:
            phrases.append((phrase, set(phrase_words)))

    if phrases:
        phrases.sort(key=lambda item: sum(item[1].intersection(terms)), reverse=True)
        phrase, phrase_words = phrases[0]
        alternatives = [word for word in terms if word not in phrase_words][:4]
        if alternatives:
            return f'"{phrase}" AND ({" OR ".join(alternatives)})'[:500]
        return f'"{phrase}"'[:500]

    anchor = max(terms, key=lambda word: (len(word), word.isdigit()))
    alternatives = [word for word in terms if word != anchor][:5]
    if alternatives:
        return f'{anchor} AND ({" OR ".join(alternatives)})'[:500]
    return anchor[:500]


def _word_set(text):
    return {
        word for _, word in _normalized_tokens(text)
        if word not in STOP_WORDS and (len(word) >= 3 or word.isdigit())
    }


def _match_strength(title, description, terms):
    if not terms:
        return 0, "Limited topic overlap", []
    title_matches = _word_set(title).intersection(terms)
    description_matches = _word_set(description).intersection(terms)
    matched = title_matches | description_matches
    score = min((0.72 * len(title_matches) + 0.28 * len(description_matches)) / len(terms), 1.0)
    if score >= 0.52 and len(matched) >= min(2, len(terms)):
        label = "Strong topic overlap"
    elif score >= 0.24:
        label = "Some topic overlap"
    else:
        label = "Limited topic overlap"
    return round(score * 100), label, sorted(matched)[:5]


def _clean_article(article, terms):
    title = str(article.get("title") or "Untitled article")[:300]
    description = str(article.get("description") or "")[:900]
    source_data = article.get("source") or {}
    source = str(source_data.get("name") or "Unknown publisher")[:120]
    url = article.get("url") or ""
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return None
    score, label, matched_terms = _match_strength(title, description, terms)
    return {
        "title": title,
        "description": description,
        "source": source,
        "published_at": str(article.get("publishedAt") or "")[:40],
        "url": url,
        "match_score": score,
        "match_label": label,
        "matched_terms": matched_terms,
        "fact_check_coverage": bool(FACT_CHECK_CUE_RE.search(f"{title} {description}")),
    }


def search_newsapi(text):
    api_key = os.getenv("NEWSAPI_KEY", "").strip()
    if not api_key:
        raise NewsAPIError("NEWSAPI_KEY is not configured on the server.")

    terms = claim_terms(text)
    query = build_search_query(text, terms)

    try:
        response = requests.get(
            NEWS_API_URL,
            params={"q": query, "pageSize": 10, "sortBy": "relevancy"},
            headers={"X-Api-Key": api_key},
            timeout=15,
        )
        payload = response.json()
        if not isinstance(payload, dict):
            raise NewsAPIError("NewsAPI returned an unexpected response.")
        if response.status_code >= 400 or payload.get("status") != "ok":
            code = payload.get("code", f"http_{response.status_code}")
            message = payload.get("message", "NewsAPI returned an error.")
            raise NewsAPIError(f"NewsAPI search failed ({code}): {message}")

        articles = []
        for article in (payload.get("articles") or [])[:10]:
            if isinstance(article, dict):
                cleaned = _clean_article(article, terms)
                if cleaned:
                    articles.append(cleaned)
        articles.sort(key=lambda article: article["match_score"], reverse=True)
        try:
            total_results = max(0, int(payload.get("totalResults", len(articles))))
        except (TypeError, ValueError):
            total_results = len(articles)
        return query, terms, total_results, articles
    except NewsAPIError:
        raise
    except (requests.RequestException, ValueError, TypeError) as exc:
        app.logger.warning("Required NewsAPI search failed (%s)", type(exc).__name__)
        raise NewsAPIError("NewsAPI could not be reached. Check the key, plan, and service logs.") from exc


def search_fact_checks(text, terms):
    """Optionally search published ClaimReview articles through Google's API."""
    api_key = os.getenv("FACTCHECK_API_KEY", "").strip()
    result = {"configured": bool(api_key), "available": False, "reviews": []}
    if not api_key:
        return result

    query = " ".join(terms) if terms else text[:300]
    try:
        response = requests.get(
            FACT_CHECK_API_URL,
            params={"query": query[:300], "pageSize": 5, "key": api_key},
            timeout=12,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError, TypeError) as exc:
        # Do not log the request URL: this API key is passed in a query parameter.
        app.logger.warning("Optional fact-check search failed (%s)", type(exc).__name__)
        return result

    if not isinstance(payload, dict):
        return result
    result["available"] = True
    seen_urls = set()
    for claim in payload.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        claim_text = str(claim.get("text") or "")[:500]
        claim_score, claim_label, matched_terms = _match_strength(claim_text, "", terms)
        if terms and claim_score < 12:
            continue
        for review in claim.get("claimReview") or []:
            if not isinstance(review, dict):
                continue
            url = review.get("url") or ""
            if not isinstance(url, str) or not url.startswith(("https://", "http://")) or url in seen_urls:
                continue
            seen_urls.add(url)
            publisher = review.get("publisher") or {}
            if not isinstance(publisher, dict):
                publisher = {}
            result["reviews"].append(
                {
                    "claim_text": claim_text,
                    "title": str(review.get("title") or "Open fact-check review")[:300],
                    "publisher": str(publisher.get("name") or "Fact-check publisher")[:120],
                    "rating": str(review.get("textualRating") or "Rating not supplied")[:120],
                    "review_date": str(review.get("reviewDate") or "")[:40],
                    "url": url,
                    "match_score": claim_score,
                    "match_label": claim_label,
                    "matched_terms": matched_terms,
                }
            )
    result["reviews"] = result["reviews"][:5]
    return result


def classifier_estimate(text):
    """Return the legacy text model's class as a clearly labeled estimate."""
    if model is None or vectorizer is None:
        return None
    try:
        transformed = vectorizer.transform([text])
        prediction = int(model.predict(transformed)[0])
        return "likely_real" if prediction == 1 else "likely_fake"
    except Exception:
        app.logger.exception("Secondary text-pattern signal failed")
        return None


def classifier_signal(estimate):
    if estimate == "likely_real":
        return "The wording resembles real-labeled training examples."
    if estimate == "likely_fake":
        return "The wording resembles fake-labeled training examples."
    return None


def summarize_coverage(total_results, articles):
    publishers = {article["source"].strip().casefold() for article in articles if article["source"].strip()}
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    recent_count = 0
    for article in articles:
        published_at = article.get("published_at") or ""
        try:
            published = datetime.fromisoformat(published_at.replace("Z", "+00:00")).astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
        recent_count += published >= cutoff

    coverage = {
        "total_results": total_results,
        "articles_shown": len(articles),
        "publisher_count": len(publishers),
        "recent_count": recent_count,
        "strong_match_count": sum(article["match_score"] >= 52 for article in articles),
        "fact_check_wording_count": sum(article["fact_check_coverage"] for article in articles),
    }
    if total_results:
        coverage["summary"] = (
            f"NewsAPI returned {total_results:,} topic-search results. The {len(articles)} shown "
            f"come from {len(publishers)} distinct publishers; {recent_count} are from the last 30 days."
        )
    else:
        coverage["summary"] = "No articles matched this topic search. Try a shorter claim, key names, or a headline."
    return coverage


@app.post("/analyze")
def analyze():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object containing news and/or image."}), 400

    news = data.get("news", "")
    if not isinstance(news, str):
        return jsonify({"error": "News content must be text."}), 400
    news = news.strip()
    if len(news) > MAX_TEXT_LENGTH:
        return jsonify({"error": f"News content must be {MAX_TEXT_LENGTH:,} characters or fewer."}), 413

    try:
        extracted_text = extract_image_text(data.get("image", ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        app.logger.error("OCR is not available: %s", exc)
        return jsonify({"error": str(exc)}), 503

    full_text = " ".join(part for part in (news, extracted_text) if part).strip()
    if not full_text:
        return jsonify({"error": "Enter a claim, headline, or readable screenshot first."}), 422

    terms = claim_terms(full_text)
    search_query = build_search_query(full_text, terms)
    try:
        search_query, terms, total_results, articles = search_newsapi(full_text)
        news_search_available = True
    except Exception as exc:
        app.logger.exception(
            "News evidence search failed; returning the text-model estimate (%s)",
            type(exc).__name__,
        )
        total_results, articles = 0, []
        news_search_available = False

    try:
        fact_checks = search_fact_checks(full_text, terms)
    except Exception as exc:
        app.logger.warning("Optional fact-check lookup failed (%s)", type(exc).__name__)
        fact_checks = {"configured": bool(os.getenv("FACTCHECK_API_KEY", "").strip()), "available": False, "reviews": []}
    coverage = summarize_coverage(total_results, articles)
    evidence_summary = coverage["summary"] if news_search_available else (
        "News search is temporarily unavailable. This review is showing the text-model estimate only; "
        "no article evidence was retrieved. Try again later to load source coverage."
    )
    if fact_checks["reviews"]:
        evidence_summary += (
            f" {len(fact_checks['reviews'])} published fact-check review(s) may be relevant; "
            "compare each review's exact claim and publisher rating."
        )
    evidence_summary += " Related coverage is context, not proof of truth or falsity."

    estimate = classifier_estimate(full_text)
    return jsonify(
        {
            "assessment": "inconclusive",
            "evidence_summary": evidence_summary,
            "search_query": search_query,
            "search_terms": terms,
            "total_results": total_results,
            "news_search_available": news_search_available,
            "articles": articles,
            "coverage": coverage,
            "fact_checks": fact_checks,
            "classifier_estimate": estimate,
            "classifier_signal": classifier_signal(estimate),
            "ocr_text": extracted_text,
        }
    )


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "The request is too large. Images must be smaller than 5 MB."}), 413


@app.errorhandler(500)
def internal_server_error(error):
    original = getattr(error, "original_exception", None)
    if original:
        app.logger.error(
            "Unhandled error while processing request",
            exc_info=(type(original), original, original.__traceback__),
        )
    return jsonify({"error": "The server could not complete the evidence review. Please try again shortly."}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
