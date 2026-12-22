import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "exhibitions_finder")]

import app as web  # noqa: E402
import bulk_import  # noqa: E402
from local_index import LocalIndex  # noqa: E402


def fake_response(status=200, body=None):
    resp = requests.Response()
    resp.status_code = status
    resp.json = lambda: body
    return resp


class BuildEsQueryTests(unittest.TestCase):
    def function_score(self, *args):
        return web.build_es_query(*args)["query"]["function_score"]

    def test_text_query(self):
        body = web.build_es_query("thai art", "", 24)
        self.assertEqual(body["size"], 24)
        must = body["query"]["function_score"]["query"]["bool"]["must"]
        self.assertEqual(must[0]["multi_match"]["query"], "thai art")
        self.assertEqual(must[0]["multi_match"]["fuzziness"], "AUTO")
        self.assertIn("title_th^3", must[0]["multi_match"]["fields"])

    def test_empty_query_matches_all(self):
        query = self.function_score("", "", 24)["query"]["bool"]
        self.assertEqual(query["must"], [{"match_all": {}}])
        self.assertEqual(query["filter"], [])

    def test_venue_filter_is_normalized(self):
        query = self.function_score("", "  ICONSIAM ", 24)["query"]["bool"]
        self.assertEqual(query["filter"], [{"term": {"venue_normalized": "iconsiam"}}])

    def test_date_decay(self):
        gauss = self.function_score("art", "", 24)["functions"][0]["gauss"]
        self.assertEqual(
            gauss["start_datetime"], {"origin": "now", "scale": "30d", "decay": 0.5}
        )


class DateDisplayTests(unittest.TestCase):
    def check(self, start, end, expected):
        source = {"start_datetime": start, "end_datetime": end}
        self.assertEqual(web.build_date_time_display(source), expected)

    def test_same_day(self):
        self.check("2025-08-06T10:00:00", "2025-08-06T19:00:00",
                   ("06 Aug 2025", "10:00 – 19:00"))

    def test_multiple_days(self):
        self.check("2025-08-06T10:00:00", "2025-08-31T19:00:00",
                   ("06 Aug 2025 – 31 Aug 2025", "10:00 – 19:00"))

    def test_midnight_is_not_shown_as_a_time(self):
        self.check("2025-08-06T00:00:00", "2025-08-31T00:00:00",
                   ("06 Aug 2025 – 31 Aug 2025", ""))
        self.check("2025-08-06T10:00:00", "2025-08-31T00:00:00",
                   ("06 Aug 2025 – 31 Aug 2025", "10:00"))

    def test_missing_or_invalid_dates(self):
        self.check("2025-08-06T10:00:00", None, ("06 Aug 2025", "10:00"))
        self.check(None, "2025-08-31T00:00:00", ("31 Aug 2025", ""))
        self.check(None, None, ("", ""))
        self.check("not a date", None, ("", ""))


class LocalIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = LocalIndex.from_file()

    def test_has_200_unique_documents(self):
        self.assertEqual(len(self.index), 200)
        self.assertEqual({d["id"] for d in self.index.documents}, set(range(200)))

    def test_english_query(self):
        docs, total = self.index.search("photography")
        self.assertGreater(total, 0)
        for doc in docs:
            self.assertIn("photograph", (doc["search_text"] + " ".join(doc["tags"])))

    def test_exact_titles_rank_first(self):
        self.assertEqual(self.index.search("alter ego")[0][0]["id"], 0)
        self.assertEqual(self.index.search("ช่วงนี้เป็นไงบ้าง")[0][0]["id"], 2)

    def test_thai_query_without_spaces_is_segmented(self):
        self.assertEqual(self.index.tokenize("นิทรรศการภาพถ่าย"), ["นิทรรศการ", "ภาพถ่าย"])
        docs, total = self.index.search("ภาพถ่าย")
        self.assertGreater(total, 0)
        for doc in docs:
            self.assertIn("ภาพถ่าย", doc["title_th"] + doc["venue_th"] + doc["description_th"])

    def test_misspelled_english_word(self):
        self.assertEqual(self.index.search("photografy"), self.index.search("photography"))

    def test_venue_filter(self):
        docs, total = self.index.search(venue="ICONSIAM", size=200)
        self.assertEqual(total, len(docs))
        self.assertGreater(total, 0)
        self.assertEqual({d["venue_normalized"] for d in docs}, {"iconsiam"})
        self.assertLess(self.index.search("art", venue="iconsiam")[1],
                        self.index.search("art")[1])

    def test_no_match(self):
        self.assertEqual(self.index.search("zzzzqqq"), ([], 0))
        self.assertEqual(self.index.search(venue="no such venue"), ([], 0))

    def test_empty_query_lists_newest_first(self):
        docs, total = self.index.search(size=200)
        starts = [d["start_datetime"] for d in docs]
        self.assertEqual(total, 200)
        self.assertEqual(starts, sorted(starts, reverse=True))

    def test_pages_do_not_overlap(self):
        pages = [self.index.search("art", offset=n, size=50)[0] for n in range(0, 200, 50)]
        ids = [d["id"] for page in pages for d in page]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), self.index.search("art")[1])

    def test_get_by_id(self):
        self.assertEqual(self.index.get(0)["title"], "Alter Ego")
        self.assertIsNone(self.index.get(999999))


class LocalRouteTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(web, "SEARCH_BACKEND", "local")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = web.app.test_client()

    def test_health(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json, {"status": "ok", "backend": "local", "documents": 200})

    def test_home_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Showing 24 of 200 results", resp.text)
        self.assertIn('<option value="iconsiam"', resp.text)

    def test_json_search_and_pagination(self):
        first = self.client.get("/?q=art&lang=th&format=json")
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json["success"])
        self.assertEqual(len(first.json["results"]), web.PAGE_SIZE)
        self.assertEqual(
            (first.json["page"], first.json["shown"], first.json["has_more"],
             first.json["next_page"]), (1, 24, True, 2))

        last_page = -(-first.json["total"] // web.PAGE_SIZE)
        last = self.client.get(f"/?q=art&format=json&page={last_page}").json
        self.assertEqual(last["shown"], last["total"])
        self.assertFalse(last["has_more"])
        self.assertIsNone(last["next_page"])

    def test_page_past_the_end_and_invalid_page(self):
        past = self.client.get("/?format=json&page=99").json
        self.assertEqual((past["results"], past["has_more"]), ([], False))
        self.assertEqual(self.client.get("/?format=json&page=abc").json["page"], 1)

    def test_detail(self):
        for ex_id in (0, 1):  # ids start at 0
            resp = self.client.get(f"/exhibition/{ex_id}")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json["doc"]["id"], ex_id)
        self.assertEqual(self.client.get("/exhibition/999999").status_code, 404)

    def test_query_is_escaped_in_html(self):
        resp = self.client.get("/?q=<script>alert(1)</script>")
        self.assertNotIn("<script>alert(1)", resp.text)


class ElasticsearchBackendTests(unittest.TestCase):
    """Elasticsearch itself is mocked here; docker compose runs the real one."""

    def setUp(self):
        for name, value in (("SEARCH_BACKEND", "elasticsearch"), ("_active_backend", None)):
            patcher = mock.patch.object(web, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = web.app.test_client()

    def test_auto_uses_elasticsearch_when_index_has_documents(self):
        with mock.patch.object(web, "SEARCH_BACKEND", "auto"), \
                mock.patch.object(web.requests, "get",
                                  return_value=fake_response(body={"count": 200})) as get:
            self.assertEqual(web.get_backend(), "elasticsearch")
            self.assertEqual(web.get_backend(), "elasticsearch")
            self.assertEqual(get.call_count, 1)

    def test_auto_falls_back_to_local(self):
        cases = {
            "unreachable": {"side_effect": requests.ConnectionError()},
            "index missing": {"return_value": fake_response(404, {})},
            "index empty": {"return_value": fake_response(200, {"count": 0})},
        }
        for name, behavior in cases.items():
            with self.subTest(case=name), \
                    mock.patch.object(web, "SEARCH_BACKEND", "auto"), \
                    mock.patch.object(web, "_active_backend", None), \
                    mock.patch.object(web.requests, "get", **behavior):
                self.assertEqual(web.get_backend(), "local")

    def test_search_results_come_from_elasticsearch(self):
        body = {"hits": {"total": {"value": 30},
                         "hits": [{"_source": {"id": 7, "title": "From ES"}}]}}
        with mock.patch.object(web.requests, "post", return_value=fake_response(body=body)) as post:
            data = self.client.get("/?q=art&format=json&page=2").json
        self.assertEqual(data["results"][0]["title"], "From ES")
        self.assertEqual(data["total"], 30)
        self.assertEqual(post.call_args.kwargs["json"]["from"], web.PAGE_SIZE)

    def test_outage_is_reported(self):
        down = {"side_effect": requests.ConnectionError()}
        with mock.patch.object(web.requests, "get", **down), \
                mock.patch.object(web.requests, "post", **down):
            self.assertEqual(self.client.get("/health").status_code, 503)
            self.assertEqual(self.client.get("/?format=json").status_code, 500)
            self.assertEqual(self.client.get("/exhibition/1").status_code, 500)
            page = self.client.get("/")
            self.assertEqual(page.status_code, 503)
            self.assertIn("search service is unavailable", page.text)


class BulkImportTests(unittest.TestCase):
    def run_import(self, bulk_response):
        with mock.patch.object(bulk_import.requests, "head", return_value=fake_response(404)), \
                mock.patch.object(bulk_import.requests, "put",
                                  return_value=fake_response()) as put, \
                mock.patch.object(bulk_import.requests, "post", **bulk_response):
            return bulk_import.main([]), put

    def test_success_creates_keyword_mapping(self):
        items = [{"index": {"_id": "0", "status": 201}}]
        code, put = self.run_import({"return_value": fake_response(body={"items": items})})
        self.assertEqual(code, 0)
        properties = put.call_args.kwargs["json"]["mappings"]["properties"]
        self.assertEqual(properties["venue_normalized"], {"type": "keyword"})

    def test_failures_exit_with_an_error(self):
        items = [{"index": {"_id": "0", "status": 400, "error": {"type": "bad"}}}]
        cases = {
            "document error in HTTP 200": {
                "return_value": fake_response(body={"errors": True, "items": items})},
            "HTTP error": {"return_value": fake_response(500, {})},
            "unreachable": {"side_effect": requests.ConnectionError()},
        }
        for name, response in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.run_import(response)[0], 1)


class PublicationTests(unittest.TestCase):
    def test_readme_has_no_private_references(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        # Built from parts so that this file does not contain them either.
        for forbidden in ("66" + "88", "@" + "student", "DewPerawis" + "/exhibitions_finder",
                          "Proposal_" + "Presentation"):
            self.assertNotIn(forbidden, readme)

    def test_no_pdf_files(self):
        self.assertEqual(list(ROOT.glob("*.pdf")), [])


if __name__ == "__main__":
    unittest.main()
