"""In-memory search over exhibitions_bulk.json, used when Elasticsearch is absent.

Ranking is field-weighted BM25. Thai is written without spaces, so Thai text is
split with a vocabulary taken from the ``th_text`` field, which the ETL step has
already segmented with PyThaiNLP. That keeps PyThaiNLP out of the web app.
"""

import difflib
import json
import math
import re
from collections import Counter
from pathlib import Path

DEFAULT_DATA_FILE = Path(__file__).resolve().parent.parent / "exhibitions_bulk.json"

K1 = 1.2
B = 0.75
PHRASE_BOOST = 5.0

# search_text and th_text already contain the title, venue, and description.
FIELD_WEIGHTS = {
    "title": 3.0,
    "title_th": 3.0,
    "tags": 2.0,
    "search_text": 1.0,
    "th_text": 1.0,
}

_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u0e00-\u0e7f]+")
_THAI_RE = re.compile(r"[\u0e00-\u0e7f]")


def load_documents(path=DEFAULT_DATA_FILE):
    """Read the documents from an Elasticsearch bulk (NDJSON) file."""
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return [row for row in rows if "index" not in row]


class LocalIndex:
    def __init__(self, documents):
        self.documents = documents
        self._by_id = {doc["id"]: doc for doc in documents}

        self._thai_vocab = {
            token
            for doc in documents
            for token in _TOKEN_RE.findall((doc.get("th_text") or "").lower())
            if len(token) > 1 and _THAI_RE.match(token)
        }
        self._max_thai_len = max(map(len, self._thai_vocab), default=0)

        self._fields = {}
        for field in FIELD_WEIGHTS:
            counts = [Counter(self._field_tokens(doc, field)) for doc in documents]
            lengths = [sum(c.values()) for c in counts]
            self._fields[field] = {
                "counts": counts,
                "lengths": lengths,
                "average": (sum(lengths) / len(lengths) if lengths else 0) or 1.0,
                "doc_freq": Counter(term for c in counts for term in c),
            }
        self._vocab = {t for f in self._fields.values() for t in f["doc_freq"]}
        self._phrases = [
            " ".join(
                str(doc.get(field) or "")
                for field in ("title", "title_th", "Venue", "venue_th",
                              "description_text", "description_th")
            ).lower()
            for doc in documents
        ]

    @classmethod
    def from_file(cls, path=DEFAULT_DATA_FILE):
        return cls(load_documents(path))

    def __len__(self):
        return len(self.documents)

    # ---------- tokenizing ----------
    def _split_thai(self, run):
        """Split a run of Thai text, preferring few unknown characters, then few words."""
        # best[i] = (unknown characters, words, start of last piece, piece is known)
        best = [(0, 0, 0, True)]
        for end in range(1, len(run) + 1):
            unknown, words, _, _ = best[end - 1]
            choice = (unknown + 1, words, end - 1, False)
            for start in range(max(0, end - self._max_thai_len), end - 1):
                if run[start:end] in self._thai_vocab:
                    unknown, words, _, _ = best[start]
                    choice = min(choice, (unknown, words + 1, start, True))
            best.append(choice)

        tokens, end = [], len(run)
        while end > 0:
            _, _, start, known = best[end]
            if known:
                tokens.append(run[start:end])
            end = start
        return tokens[::-1]

    def tokenize(self, text):
        tokens = []
        for run in _TOKEN_RE.findall(str(text or "").lower()):
            tokens.extend(self._split_thai(run) if _THAI_RE.match(run) else [run])
        return tokens

    def _field_tokens(self, doc, field):
        value = doc.get(field)
        if isinstance(value, list):
            value = " ".join(value)
        if field == "th_text":  # already segmented by the ETL step
            return _TOKEN_RE.findall((value or "").lower())
        return self.tokenize(value)

    def _correct(self, term):
        """Replace a misspelled Latin word with the closest indexed word."""
        if term in self._vocab or len(term) < 4 or _THAI_RE.match(term):
            return term
        close = difflib.get_close_matches(term, self._vocab, n=1, cutoff=0.8)
        return close[0] if close else term

    # ---------- searching ----------
    def _score(self, i, terms, phrase):
        score = 0.0
        for field, weight in FIELD_WEIGHTS.items():
            data = self._fields[field]
            counts = data["counts"][i]
            norm = K1 * (1 - B + B * data["lengths"][i] / data["average"])
            for term in terms:
                tf = counts.get(term, 0)
                if tf:
                    df = data["doc_freq"][term]
                    idf = math.log(1 + (len(self.documents) - df + 0.5) / (df + 0.5))
                    score += weight * idf * tf * (K1 + 1) / (tf + norm)
        if len(phrase) > 1 and phrase in self._phrases[i]:
            score += PHRASE_BOOST
        return score

    def search(self, q="", venue="", offset=0, size=24):
        """Return (documents on this page, total matches)."""
        phrase = " ".join(q.lower().split())
        venue = venue.strip().lower()
        terms = {self._correct(term) for term in self.tokenize(phrase)}

        matches = []
        for i, doc in enumerate(self.documents):
            if venue and doc.get("venue_normalized") != venue:
                continue
            score = self._score(i, terms, phrase) if phrase else 0.0
            if score > 0 or not phrase:
                matches.append((score, doc.get("start_datetime") or "", i))

        # Best score first; newest exhibition first when scores are equal.
        matches.sort(reverse=True)
        page = [self.documents[i] for _, _, i in matches[offset : offset + size]]
        return page, len(matches)

    def get(self, ex_id):
        return self._by_id.get(ex_id)

    def venues(self):
        return sorted({d["venue_normalized"] for d in self.documents
                       if d.get("venue_normalized")})
