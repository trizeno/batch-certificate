"""Tests for this app. Run with:  python -m unittest -v

By default the tests use `mongomock` (an in-memory MongoDB stand-in), so no
server is needed. Set TRIZENO_TEST_MONGODB_URI to run them against a real
MongoDB instead; they then use (and drop) the database named in TEST_DB.
"""
import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from app import DEFAULT_DB, ROUTES, Store, build_server, seed

TEST_DB = DEFAULT_DB + "_test"


def open_test_db():
    uri = os.environ.get("TRIZENO_TEST_MONGODB_URI")
    if uri:
        from pymongo import MongoClient
        return MongoClient(uri, serverSelectionTimeoutMS=10000)[TEST_DB]
    import mongomock
    return mongomock.MongoClient()[TEST_DB]


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = open_test_db()

    @classmethod
    def tearDownClass(cls):
        cls.db.client.drop_database(TEST_DB)

    def setUp(self):
        self.store = Store(self.db)
        self.store.reset()
        seed(self.store)
        self.server = build_server(ROUTES, self.store, port=0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


class OneToOneTest(ApiTest):
    def test_health(self):
        self.assertEqual(self.call("GET", "/health")[1]["relationship"], "one-to-one")

    def test_seeded_lineage_both_directions(self):
        s, body = self.call("GET", "/lineage/batch/BATCH-0001")
        self.assertEqual(s, 200)
        self.assertEqual(body["certificate"]["certificate_id"], "QC-0001")
        self.assertEqual(body["certificate"]["grade"], "A")
        s, body = self.call("GET", "/lineage/certificate/QC-0002")
        self.assertEqual(body["batch"]["batch_id"], "BATCH-0002")
        self.assertEqual(body["certificate"]["grade"], "B")
        self.assertIsNone(self.call("GET", "/lineage/batch/BATCH-0003")[1]["certificate"])

    def test_second_certificate_rejected(self):
        s, body = self.call("POST", "/batches/BATCH-0001/certificate",
                            {"inspector": "X", "issued_on": "2026-12-03"})
        self.assertEqual((s, body["error"]["code"]), (409, "already_certified"))

    def test_create_and_certify_rejected_grade(self):
        s, b = self.call("POST", "/batches/BATCH-0003/certificate", {"inspector": "A. Shah", "issued_on": "2026-12-02"})
        self.assertEqual((s, b["grade"], b["certificate_id"]), (201, "REJECTED", "QC-0003"))

    def test_validation_and_not_found(self):
        self.assertEqual(self.call("POST", "/batches", {"farm_code": "F"})[0], 400)
        self.assertEqual(self.call("GET", "/batches/BATCH-9999")[0], 404)
        s, b = self.call("POST", "/batches/BATCH-0003/certificate", {"inspector": "A", "issued_on": "2026-11-01"})
        self.assertEqual(s, 422)

    def test_deterministic_ids(self):
        s, b = self.call("POST", "/batches", {"farm_code": "FARM-009", "collected_on": "2026-12-05",
                                              "volume_liters": 100, "fat_pct": 3.6, "snf_pct": 8.6,
                                              "bacteria_cfu_per_ml": 1000})
        self.assertEqual((s, b["batch_id"]), (201, "BATCH-0004"))



class PersistenceTest(ApiTest):
    def test_data_survives_a_new_server_on_the_same_database(self):
        self.call("POST", "/batches/BATCH-0003/certificate", {"inspector": "A. Shah", "issued_on": "2026-12-02"})
        self.tearDown()
        self.server = build_server(ROUTES, Store(self.db), port=0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.assertEqual(self.call("GET", "/lineage/batch/BATCH-0003")[1]["certificate"]["certificate_id"], "QC-0003")
        s, b = self.call("POST", "/batches", {"farm_code": "F", "collected_on": "2026-12-05", "volume_liters": 1,
                                              "fat_pct": 1, "snf_pct": 1, "bacteria_cfu_per_ml": 1})
        self.assertEqual(b["batch_id"], "BATCH-0004")

    def test_failed_validation_does_not_consume_an_id(self):
        self.call("POST", "/batches", {"farm_code": "F"})
        s, b = self.call("POST", "/batches", {"farm_code": "F", "collected_on": "2026-12-05", "volume_liters": 1,
                                              "fat_pct": 1, "snf_pct": 1, "bacteria_cfu_per_ml": 1})
        self.assertEqual(b["batch_id"], "BATCH-0004")

    def test_internal_fields_are_hidden(self):
        b = self.call("GET", "/batches")[1]["batches"][0]
        self.assertNotIn("_id", b)
        self.assertNotIn("_seq", b)


if __name__ == "__main__":
    unittest.main()
