import os
from datetime import datetime   # For parsing and formatting datetime

import requests
from flask import Flask, jsonify, render_template, request

from local_index import LocalIndex

app = Flask(__name__)

# ---------- configuration ----------
ELASTICSEARCH_URL = os.environ.get("ELASTICSEARCH_URL", "http://localhost:9200").rstrip("/")
SEARCH_BACKEND = os.environ.get("SEARCH_BACKEND", "auto").lower()  # elasticsearch | local | auto
if SEARCH_BACKEND not in ("elasticsearch", "local", "auto"):
    raise ValueError("SEARCH_BACKEND must be 'elasticsearch', 'local', or 'auto'")

# Elasticsearch endpoints
ES_INDEX_URL = f"{ELASTICSEARCH_URL}/exhibitions"
ES_SEARCH_URL = f"{ES_INDEX_URL}/_search"
ES_DOC_URL = f"{ES_INDEX_URL}/_doc"
ES_COUNT_URL = f"{ES_INDEX_URL}/_count"

PAGE_SIZE = 24  # Number of results per page / batch

_active_backend = None
_local_index = None


# ---------- backend selection ----------

def get_local_index():
    """Load the 200 bundled exhibitions on first use."""
    global _local_index
    if _local_index is None:
        _local_index = LocalIndex.from_file()
    return _local_index


def es_document_count(timeout=5):
    resp = requests.get(ES_COUNT_URL, timeout=timeout)
    resp.raise_for_status()
    return resp.json()["count"]


def get_backend():
    """
    Return "elasticsearch" or "local".
    In auto mode Elasticsearch is checked once, on the first request; an
    unreachable server or a missing/empty index selects the local backend.
    """
    global _active_backend
    if SEARCH_BACKEND != "auto":
        return SEARCH_BACKEND
    if _active_backend is None:
        try:
            _active_backend = "elasticsearch" if es_document_count(timeout=1) else "local"
        except (requests.RequestException, ValueError, KeyError):
            _active_backend = "local"
        print("Search backend:", _active_backend)
    return _active_backend


# ---------- Elasticsearch queries ----------

def get_venues_list():
    if get_backend() == "local":
        return get_local_index().venues()

    body = {
        "size": 0,    # no hits, only aggregations
        "aggs": {
            "venues": {
                "terms": {
                    "field": "venue_normalized",
                    "size": 200,
                    "order": {"_key": "asc"}    # alphabetical order
                }
            }
        }
    }
    try:
        resp = requests.post(ES_SEARCH_URL, json=body, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        buckets = data.get("aggregations", {}).get("venues", {}).get("buckets", [])
        return [b["key"] for b in buckets if b.get("key")]
    except Exception as e:
        print("ES venue aggs error:", e)
        return []


def build_es_query(q, venue, size):
    must_clauses = []
    filter_clauses = []

    if q:
        # Multi-field match with boosts
        must_clauses.append({
            "multi_match": {
                "query": q,
                "fuzziness": "AUTO",
                "fields": [
                    "title^3",
                    "title_th^3",
                    "description_text",
                    "description_th",
                    "search_text",
                    "th_text",
                    "tags^2"
                ]
            }
        })
    else:
        must_clauses.append({"match_all": {}})    # no query, match all

    if venue:
        filter_clauses.append({
            "term": {
                "venue_normalized": venue.strip().lower()
            }
        })

    # Function score to prioritize upcoming exhibitions
    body = {
        "size": size,
        "query": {
            "function_score": {
                "query": {
                    "bool": {
                        "must": must_clauses,
                        "filter": filter_clauses
                    }
                },
                "functions": [
                    {
                        "gauss": {
                            "start_datetime": {
                                "origin": "now",
                                "scale": "30d",
                                "decay": 0.5
                            }
                        }
                    }
                ],
                "score_mode": "sum",
                "boost_mode": "sum"
            }
        }
    }
    return body


# ---------- helper format for date/time formatting ----------

def _parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str)
    except Exception:
        return None


def _fmt_date(dt_obj):
    # เช่น 06 Aug 2025
    return dt_obj.strftime("%d %b %Y")


def _fmt_time(dt_obj):
    # 24 ชั่วโมง เช่น 10:00
    return dt_obj.strftime("%H:%M")


def build_date_time_display(src):
    """
    รับ _source จาก ES แล้วคืน (date_range, time_range)
    - date_range เช่น "06 Aug 2025 – 31 Aug 2025"
    - time_range เช่น "10:00 – 19:00" (ถ้ามีเวลา)
    """
    start_raw = src.get("start_datetime")
    end_raw = src.get("end_datetime")
    start_dt = _parse_iso(start_raw)
    end_dt = _parse_iso(end_raw)

    date_range = ""
    time_range = ""

    if start_dt and end_dt:
        # Format date
        if start_dt.date() == end_dt.date():
            date_range = _fmt_date(start_dt)
        else:
            date_range = f"{_fmt_date(start_dt)} – {_fmt_date(end_dt)}"

        # Format time if not midnight
        start_has_time = not (start_dt.hour == 0 and start_dt.minute == 0)
        end_has_time = not (end_dt.hour == 0 and end_dt.minute == 0)

        if start_has_time or end_has_time:
            if start_has_time and end_has_time:
                if start_dt.time() == end_dt.time():
                    time_range = _fmt_time(start_dt)
                else:
                    time_range = f"{_fmt_time(start_dt)} – {_fmt_time(end_dt)}"
            elif start_has_time:
                time_range = _fmt_time(start_dt)
            elif end_has_time:
                time_range = _fmt_time(end_dt)

    elif start_dt:
        date_range = _fmt_date(start_dt)
        if not (start_dt.hour == 0 and start_dt.minute == 0):
            time_range = _fmt_time(start_dt)

    elif end_dt:
        date_range = _fmt_date(end_dt)
        if not (end_dt.hour == 0 and end_dt.minute == 0):
            time_range = _fmt_time(end_dt)

    return date_range, time_range


# ---------- search and lookup ----------

def search_documents(q, venue, offset, size):
    """Return (documents, total) from the active backend."""
    if get_backend() == "local":
        return get_local_index().search(q, venue, offset, size)

    body = build_es_query(q, venue, size=size)
    body["from"] = offset
    resp = requests.post(ES_SEARCH_URL, json=body, timeout=5)
    resp.raise_for_status()
    hits = resp.json().get("hits", {})
    docs = [h.get("_source", {}) for h in hits.get("hits", [])]
    return docs, hits.get("total", {}).get("value", len(docs))


def get_document(ex_id):
    """Return one document from the active backend, or None if it does not exist."""
    if get_backend() == "local":
        return get_local_index().get(ex_id)

    resp = requests.get(f"{ES_DOC_URL}/{ex_id}", timeout=5)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json().get("_source", {})


def to_result(src):
    """Convert a stored document to the shape used by the page and the JSON API."""
    date_range, time_range = build_date_time_display(src)
    return {
        "id": src.get("id"),
        "title": src.get("title"),
        "title_th": src.get("title_th"),
        "venue": src.get("Venue"),
        "venue_th": src.get("venue_th"),
        "start_datetime": src.get("start_datetime"),
        "end_datetime": src.get("end_datetime"),
        "date_range": date_range,
        "time_range": time_range,
        "img_url": src.get("img_url"),
        "img_alt": src.get("img_alt"),
        "tags": src.get("tags") or [],
        "source_url": src.get("source_url"),
        "description_text": src.get("description_text"),
        "description_th": src.get("description_th"),
    }


# ---------- Flask routes ----------

@app.route("/", methods=["GET"])
def search():
    q = request.args.get("q", "").strip()
    venue = request.args.get("venue", "").strip()
    lang = request.args.get("lang", "en").lower()
    if lang not in ("en", "th"):
        lang = "en"

    # Get page number
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1

    as_json = request.args.get("format", "html").lower() == "json"

    # JSON (AJAX "load more") returns one page; HTML returns every page so far.
    offset = (page - 1) * PAGE_SIZE if as_json else 0
    size = PAGE_SIZE if as_json else page * PAGE_SIZE

    error = False
    try:
        docs, total = search_documents(q, venue, offset, size)
    except Exception as e:
        print("Search error:", e)
        if as_json:
            return jsonify({"success": False, "error": "Search backend error"}), 500
        docs, total, error = [], 0, True

    results = [to_result(src) for src in docs]
    shown = min(offset + len(results), total)
    has_more = shown < total and bool(results)
    next_page = page + 1 if has_more else None

    if as_json:
        return jsonify({
            "success": True,
            "results": results,
            "total": total,
            "shown": shown,
            "has_more": has_more,
            "next_page": next_page,
            "page": page,
        })

    html = render_template(
        "index.html",
        q=q,
        venue=venue,
        results=results,
        total=total,
        venues=get_venues_list(),
        lang=lang,
        page=page,
        shown=shown,
        has_more=has_more,
        next_page=next_page,
        error=error,
    )
    return html, (503 if error else 200)


@app.route("/exhibition/<int:ex_id>", methods=["GET"])
def exhibition_detail(ex_id):
    try:
        src = get_document(ex_id)
    except Exception as e:
        print("Detail error:", e)
        return jsonify({"success": False, "error": "Server error"}), 500
    if src is None:
        return jsonify({"success": False, "error": "Not found"}), 404
    return jsonify({"success": True, "doc": to_result(src)})


@app.route("/health", methods=["GET"])
def health():
    backend = get_backend()
    try:
        count = len(get_local_index()) if backend == "local" else es_document_count()
    except Exception as e:
        print("Health check error:", e)
        return jsonify({"status": "error", "backend": backend, "documents": 0}), 503
    return jsonify({"status": "ok", "backend": backend, "documents": count})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
