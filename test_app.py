"""Tests for this app. Run with:  python -m unittest -v"""
import json
import threading
import unittest
import urllib.error
import urllib.request

from app import create_server


class ApiTest(unittest.TestCase):
    SEED = True

    def setUp(self):
        self.server = create_server(port=0, seed_data=self.SEED)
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


if __name__ == "__main__":
    unittest.main()
