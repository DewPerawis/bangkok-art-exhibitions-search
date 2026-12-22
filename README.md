# Bangkok Art Exhibitions Search

A bilingual (English and Thai) vertical search engine for 200 art exhibitions in Bangkok, built with Flask and Elasticsearch. A built-in local index lets you try it without installing Elasticsearch.

## Quick start

Requires Python 3.10 or newer.

```bash
pip install -r requirements.txt
python exhibitions_finder/app.py
```

Open <http://127.0.0.1:5000>. If no Elasticsearch index is found, the app searches the bundled dataset in memory.

## Features

- **Bilingual search** over titles, descriptions, venues, and tags, with typo tolerance for English words.
- **Venue filter** based on normalized venue names, so "BACC" and "หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร" are the same place.
- **Relevance tuning:** titles and tags weigh more than body text. With Elasticsearch, exhibitions that start close to today also rank higher.
- **Web interface** in English and Thai with "load more" paging, a detail view, and keyword highlighting.
- **JSON API** for the same searches.

## Architecture

```mermaid
flowchart LR
    CSV[data.csv] --> ETL["prepare_data.py<br/>PyThaiNLP word segmentation<br/>RapidFuzz venue matching"]
    ETL --> N["exhibitions_bulk.json<br/>200 documents"]
    N -->|bulk_import.py| ES[(Elasticsearch)]
    N --> L["Local index<br/>in-memory BM25"]
    ES --> F[Flask app]
    L --> F
    F --> UI[Web page and JSON API]
```

| | Elasticsearch backend | Local backend |
|---|---|---|
| Purpose | Original project | Demo and tests without a server |
| Ranking | `multi_match` with field boosts and `AUTO` fuzziness, plus a Gaussian date decay | Field-weighted BM25 with an exact-phrase bonus |
| Thai | Query is matched against text segmented by PyThaiNLP | Query is split with the vocabulary of that segmented text |

The two backends rank differently, so the order of results is not identical.

## Run with Elasticsearch

```bash
docker compose up --build -d
docker compose exec web python bulk_import.py
```

Open <http://127.0.0.1:5000>. Security is disabled in this Elasticsearch container, so use it for local development only.

To use your own server, set `ELASTICSEARCH_URL`, run `python bulk_import.py`, then start the app. Add `--recreate` to rebuild an existing index.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SEARCH_BACKEND` | `auto` | `elasticsearch`, `local`, or `auto` (checks Elasticsearch once, on the first request) |
| `ELASTICSEARCH_URL` | `http://localhost:9200` | Elasticsearch address |
| `HOST`, `PORT` | `127.0.0.1`, `5000` | Address the app listens on |
| `FLASK_DEBUG` | off | Set to `1` for debug mode |

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /?q=&venue=&lang=en\|th&page=` | Search page |
| `GET /?q=&venue=&page=&format=json` | One page of 24 results with paging fields |
| `GET /exhibition/<id>` | One exhibition as JSON, or 404 |
| `GET /health` | Active backend and document count, or 503 |

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests run against the real 200-document dataset with the local backend. Elasticsearch responses are mocked.

## Rebuild the dataset

```bash
pip install -r requirements-etl.txt
python prepare_data.py
```

This cleans `data.csv`, segments Thai text, normalizes venues, and overwrites `exhibitions_bulk.json`.

## Limitations

- The dataset is a snapshot of exhibitions that started between January and October 2025. It is not updated.
- Search quality has not been measured with relevance judgments, so no precision or recall is claimed.
- Exhibition images are loaded from the source website and may disappear.

## Data source

Exhibition listings come from [thailandexhibition.com](https://www.thailandexhibition.com) and were collected for coursework. Text and images belong to their owners, and every record keeps its source link. Contact people, phone numbers, and email addresses were removed from the CSV files.

## My role and contribution

**Perawis Buranasing (Dew)** implemented the system end to end: the data pipeline, Thai and English text processing, venue normalization, Elasticsearch queries, the Flask app, and the web interface.

## Academic context

ITCS441 Information Retrieval and Text Mining, Faculty of ICT, Mahidol University. Teammates: Phana Mahachairachun, Pittinon Piyacharoenwattana, Pathompong Prasitphol, and Rittipak Pakseepang.
