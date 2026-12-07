"""Trizeno — see README.md. Python 3.9+ standard library only."""
# ---------------------------------------------------------------------------
# Minimal HTTP/JSON plumbing (Python standard library only, no randomness).
# ---------------------------------------------------------------------------
import argparse
import json
import re
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def not_found(kind, ident):
    return ApiError(404, "not_found", f"{kind} '{ident}' does not exist")


def field(body, name, kind):
    """Read and validate one required field from a JSON body."""
    if name not in body:
        raise ApiError(400, "validation_error", f"'{name}' is required")
    value = body[name]
    if kind == "str":
        if not isinstance(value, str) or not value.strip():
            raise ApiError(400, "validation_error", f"'{name}' must be a non-empty string")
        return value.strip()
    if kind == "date":
        try:
            return date.fromisoformat(value).isoformat()
        except (TypeError, ValueError):
            raise ApiError(400, "validation_error", f"'{name}' must be a date in YYYY-MM-DD format")
    if kind in ("positive", "percent", "non_negative_int"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ApiError(400, "validation_error", f"'{name}' must be a number")
        if kind == "positive" and value <= 0:
            raise ApiError(400, "validation_error", f"'{name}' must be greater than 0")
        if kind == "percent" and not 0 <= value <= 100:
            raise ApiError(400, "validation_error", f"'{name}' must be between 0 and 100")
        if kind == "non_negative_int" and (not isinstance(value, int) or value < 0):
            raise ApiError(400, "validation_error", f"'{name}' must be a whole number >= 0")
        return round(float(value), 2) if kind != "non_negative_int" else value
    raise ValueError(kind)


def r2(x):
    return round(x + 0.0, 2)


def make_handler(routes, store):
    compiled = [(m, re.compile("^" + p + "$"), fn) for m, p, fn in routes]

    class Handler(BaseHTTPRequestHandler):
        server_version = "Trizeno/1.0"

        def log_message(self, fmt, *args):  # keep output quiet and deterministic
            pass

        def _send(self, status, payload):
            data = json.dumps(payload, indent=2).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, method):
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            try:
                allowed = False
                for m, rx, fn in compiled:
                    match = rx.match(path)
                    if not match:
                        continue
                    allowed = True
                    if m != method:
                        continue
                    body = {}
                    if method == "POST":
                        length = int(self.headers.get("Content-Length") or 0)
                        raw = self.rfile.read(length) if length else b"{}"
                        try:
                            body = json.loads(raw or b"{}")
                        except json.JSONDecodeError:
                            raise ApiError(400, "invalid_json", "request body must be valid JSON")
                        if not isinstance(body, dict):
                            raise ApiError(400, "invalid_json", "request body must be a JSON object")
                    status, payload = fn(store, *match.groups(), body=body)
                    return self._send(status, payload)
                if allowed:
                    raise ApiError(405, "method_not_allowed", f"{method} is not allowed on {path}")
                raise ApiError(404, "not_found", f"no route for {path}")
            except ApiError as e:
                self._send(e.status, {"error": {"code": e.code, "message": e.message}})

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def make_server(routes, store_factory, seed_fn, port, seed):
    store = store_factory()
    if seed:
        seed_fn(store)
    return HTTPServer(("127.0.0.1", port), make_handler(routes, store))


def main(name, routes, store_factory, seed_fn, default_port):
    ap = argparse.ArgumentParser(description=name)
    ap.add_argument("--port", type=int, default=default_port)
    ap.add_argument("--seed", action="store_true", help="load the deterministic sample data")
    args = ap.parse_args()
    srv = make_server(routes, store_factory, seed_fn, args.port, args.seed)
    print(f"{name} listening on http://127.0.0.1:{args.port} (seed={'on' if args.seed else 'off'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------------
# Domain: ONE-TO-ONE  —  Milk Batch  <->  Quality Certificate
# Every batch can have at most one certificate; every certificate belongs to
# exactly one batch. The certificate id is derived from the batch id.
# ---------------------------------------------------------------------------

def grade_for(batch):
    """Deterministic grading rules (see README)."""
    f, s, b = batch["fat_pct"], batch["snf_pct"], batch["bacteria_cfu_per_ml"]
    if f >= 3.5 and s >= 8.5 and b <= 100_000:
        return "A"
    if f >= 3.0 and s >= 8.0 and b <= 300_000:
        return "B"
    return "REJECTED"


class Store:
    def __init__(self):
        self.batches = {}        # batch_id -> batch
        self.certificates = {}   # certificate_id -> certificate
        self.next_batch = 1


def create_batch(store, body):
    batch = {
        "batch_id": f"BATCH-{store.next_batch:04d}",
        "farm_code": field(body, "farm_code", "str"),
        "collected_on": field(body, "collected_on", "date"),
        "volume_liters": field(body, "volume_liters", "positive"),
        "fat_pct": field(body, "fat_pct", "percent"),
        "snf_pct": field(body, "snf_pct", "percent"),
        "bacteria_cfu_per_ml": field(body, "bacteria_cfu_per_ml", "non_negative_int"),
        "certificate_id": None,
    }
    store.next_batch += 1
    store.batches[batch["batch_id"]] = batch
    return 201, batch


def list_batches(store, body):
    return 200, {"batches": list(store.batches.values())}


def get_batch(store, batch_id, body):
    if batch_id not in store.batches:
        raise not_found("batch", batch_id)
    return 200, store.batches[batch_id]


def issue_certificate(store, batch_id, body):
    batch = get_batch(store, batch_id, body)[1]
    if batch["certificate_id"]:
        raise ApiError(409, "already_certified",
                       f"batch '{batch_id}' already has certificate '{batch['certificate_id']}'")
    cert_id = "QC-" + batch_id.split("-", 1)[1]
    cert = {
        "certificate_id": cert_id,
        "batch_id": batch_id,
        "inspector": field(body, "inspector", "str"),
        "issued_on": field(body, "issued_on", "date"),
        "grade": grade_for(batch),
    }
    if cert["issued_on"] < batch["collected_on"]:
        raise ApiError(422, "invalid_date", "'issued_on' cannot be before the batch 'collected_on' date")
    store.certificates[cert_id] = cert
    batch["certificate_id"] = cert_id
    return 201, cert


def list_certificates(store, body):
    return 200, {"certificates": list(store.certificates.values())}


def get_certificate(store, cert_id, body):
    if cert_id not in store.certificates:
        raise not_found("certificate", cert_id)
    return 200, store.certificates[cert_id]


def lineage_from_batch(store, batch_id, body):
    batch = get_batch(store, batch_id, body)[1]
    cert = store.certificates.get(batch["certificate_id"])
    return 200, {"relationship": "one-to-one", "batch": batch, "certificate": cert}


def lineage_from_certificate(store, cert_id, body):
    cert = get_certificate(store, cert_id, body)[1]
    return 200, {"relationship": "one-to-one", "certificate": cert,
                 "batch": store.batches[cert["batch_id"]]}


def health(store, body):
    return 200, {"status": "ok", "app": "trizeno-batch-certificate", "relationship": "one-to-one"}


ROUTES = [
    ("GET", r"/health", health),
    ("POST", r"/batches", create_batch),
    ("GET", r"/batches", list_batches),
    ("GET", r"/batches/([^/]+)", get_batch),
    ("POST", r"/batches/([^/]+)/certificate", issue_certificate),
    ("GET", r"/certificates", list_certificates),
    ("GET", r"/certificates/([^/]+)", get_certificate),
    ("GET", r"/lineage/batch/([^/]+)", lineage_from_batch),
    ("GET", r"/lineage/certificate/([^/]+)", lineage_from_certificate),
]


def seed(store):
    """Deterministic sample data: three batches, two certified."""
    create_batch(store, {"farm_code": "FARM-001", "collected_on": "2026-12-01", "volume_liters": 500,
                         "fat_pct": 4.1, "snf_pct": 8.7, "bacteria_cfu_per_ml": 45000})
    create_batch(store, {"farm_code": "FARM-002", "collected_on": "2026-12-01", "volume_liters": 320,
                         "fat_pct": 3.2, "snf_pct": 8.1, "bacteria_cfu_per_ml": 210000})
    create_batch(store, {"farm_code": "FARM-003", "collected_on": "2026-12-02", "volume_liters": 410,
                         "fat_pct": 2.8, "snf_pct": 7.9, "bacteria_cfu_per_ml": 520000})
    issue_certificate(store, "BATCH-0001", body={"inspector": "R. Iyer", "issued_on": "2026-12-01"})
    issue_certificate(store, "BATCH-0002", body={"inspector": "R. Iyer", "issued_on": "2026-12-02"})


def create_server(port=8001, seed_data=False):
    return make_server(ROUTES, Store, seed, port, seed_data)


if __name__ == "__main__":
    main("Trizeno Batch Certificate (one-to-one)", ROUTES, Store, seed, 8001)
