"""Create the Elasticsearch index and load exhibitions_bulk.json into it.

Usage:
    python bulk_import.py             # create the index if needed, then load
    python bulk_import.py --recreate  # delete the index first
"""

import argparse
import os
import sys
from pathlib import Path

import requests

ELASTICSEARCH_URL = os.environ.get("ELASTICSEARCH_URL", "http://localhost:9200").rstrip("/")
INDEX_URL = f"{ELASTICSEARCH_URL}/exhibitions"

# Path to the bulk JSON file containing Elasticsearch bulk operations
BULK_FILE = Path(__file__).resolve().parent / "exhibitions_bulk.json"

# venue_normalized must be a keyword: the app filters and aggregates on it.
INDEX_BODY = {
    "mappings": {
        "properties": {
            "venue_normalized": {"type": "keyword"},
            "start_datetime": {"type": "date"},
            "end_datetime": {"type": "date"},
        }
    }
}


def ensure_index(recreate=False):
    if recreate:
        resp = requests.delete(INDEX_URL, timeout=30)
        if resp.status_code != 404:
            resp.raise_for_status()
    elif requests.head(INDEX_URL, timeout=30).status_code == 200:
        print("Index 'exhibitions' already exists (use --recreate to rebuild it)")
        return
    requests.put(INDEX_URL, json=INDEX_BODY, timeout=30).raise_for_status()
    print("Created index 'exhibitions'")


def load_documents():
    """Send the NDJSON file to the bulk API and return the number of documents."""
    with open(BULK_FILE, "rb") as f:
        resp = requests.post(
            f"{ELASTICSEARCH_URL}/_bulk?refresh=true",
            headers={"Content-Type": "application/x-ndjson"},
            data=f,
            timeout=120,
        )
    resp.raise_for_status()

    # The bulk API returns HTTP 200 even when individual documents fail.
    items = resp.json()["items"]
    errors = [item["index"]["error"] for item in items if "error" in item["index"]]
    if errors:
        raise RuntimeError(f"{len(errors)} of {len(items)} documents failed: {errors[0]}")
    return len(items)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recreate", action="store_true",
                        help="delete the existing index before loading")
    args = parser.parse_args(argv)
    try:
        ensure_index(args.recreate)
        count = load_documents()
    except (OSError, RuntimeError, KeyError, ValueError) as e:
        print(f"Import failed: {e}", file=sys.stderr)
        return 1
    print(f"Imported {count} documents into {INDEX_URL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
