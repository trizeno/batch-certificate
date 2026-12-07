# Trizeno Batch Certificate — one-to-one lineage

A small, deterministic HTTP service backed by MongoDB for **Trizeno**, a milk production and distribution system.
It demonstrates a **one-to-one (1:1)** data-lineage relationship: every **milk batch** can have exactly one
**quality certificate**, and every certificate belongs to exactly one batch.

- Language: Python 3.9+, one runtime dependency: `pymongo`
- Storage: **MongoDB** (local server or MongoDB Atlas), database `trizeno_batch_certificate` by default
- Default port: `8001`

---

## 1. Domain

When milk is collected from a farm, Trizeno records it as a **batch** together with its lab readings:

| Reading | Meaning |
|---|---|
| `fat_pct` | Milk fat, as a percentage of weight |
| `snf_pct` | Solids-not-fat (proteins, lactose, minerals), as a percentage |
| `bacteria_cfu_per_ml` | Total bacterial count, in colony-forming units per millilitre |

A quality inspector then **issues a certificate** for the batch. The certificate fixes the batch's commercial
**grade** (`A`, `B` or `REJECTED`), which downstream systems use to decide price and whether the milk may be sold.

A batch is certified once and only once. Re-certifying would allow the same milk to carry two different grades,
so the service refuses it.

## 2. Lineage relationship: one-to-one

```
   ┌────────────────┐   1        1   ┌──────────────────────┐
   │  Milk Batch    │◄──────────────►│ Quality Certificate  │
   │  BATCH-0001    │                │ QC-0001              │
   └────────────────┘                └──────────────────────┘
```

| Direction | Question answered | Endpoint |
|---|---|---|
| Forward (batch → certificate) | "Has this milk been certified, and what grade did it get?" | `GET /lineage/batch/{batch_id}` |
| Backward (certificate → batch) | "Which milk does this certificate describe?" | `GET /lineage/certificate/{certificate_id}` |

How the 1:1 rule is enforced:

1. The certificate id is **derived** from the batch id: `BATCH-0007` → `QC-0007`. Two certificates for one batch cannot exist.
2. A batch stores `certificate_id`, and a certificate stores `batch_id`, so both directions are a direct lookup.
3. A second `POST /batches/{id}/certificate` returns **409 `already_certified`**.

## 3. Data model

### Batch

| Field | Type | Notes |
|---|---|---|
| `batch_id` | string | Assigned by the server: `BATCH-0001`, `BATCH-0002`, … in creation order |
| `farm_code` | string | The farm that produced the milk (free text, e.g. `FARM-001`) |
| `collected_on` | date `YYYY-MM-DD` | Collection date |
| `volume_liters` | number > 0 | Rounded to 2 decimals |
| `fat_pct` | number 0–100 | |
| `snf_pct` | number 0–100 | |
| `bacteria_cfu_per_ml` | integer ≥ 0 | |
| `certificate_id` | string or `null` | Set when the certificate is issued |

### Quality certificate

| Field | Type | Notes |
|---|---|---|
| `certificate_id` | string | `QC-` + the batch number (`QC-0001` for `BATCH-0001`) |
| `batch_id` | string | The one batch this certificate covers |
| `inspector` | string | Name of the inspector |
| `issued_on` | date `YYYY-MM-DD` | Cannot be before the batch's `collected_on` |
| `grade` | `A` \| `B` \| `REJECTED` | Calculated by the rules below, never supplied by the client |

### Storage in MongoDB

| Collection | Key | Indexes |
|---|---|---|
| `batches` | `_id` = `batch_id` | — |
| `certificates` | `_id` = `certificate_id` | unique on `batch_id` (MongoDB itself refuses a second certificate for a batch) |
| `counters` | `_id` = counter name (`batch`) | — |

- Each document's `_id` is its business id, so a lookup by id is a primary-key read.
- Each document also stores a hidden `_seq` number used to return lists in creation order.
  `_id` and `_seq` are never returned by the API.
- New ids come from the `counters` collection using an atomic `$inc`, so they stay sequential across
  restarts and across processes. An id is only taken after the request passes validation, so a rejected
  request never leaves a gap.
- Derived values (totals, blends, remaining volume) are calculated from the stored documents on every read;
  they are never stored, so they cannot go stale.

## 4. Deterministic rules

The grade is a pure function of the batch readings. The same readings always give the same grade.

| Grade | fat_pct | snf_pct | bacteria_cfu_per_ml |
|---|---|---|---|
| `A` | ≥ 3.5 | ≥ 8.5 | ≤ 100,000 |
| `B` | ≥ 3.0 | ≥ 8.0 | ≤ 300,000 |
| `REJECTED` | anything that does not meet grade B | | |

Rules are checked top to bottom; the first match wins. There are no random values, no clocks and no
generated UUIDs: ids are sequential and all dates come from the request.

## 5. Running

### 5.1 Install

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # pymongo
```

For a `mongodb+srv://` (Atlas) connection string, `pymongo` also needs `dnspython`, which `pip install "pymongo[srv]"` adds.

### 5.2 Configure

Settings come from environment variables; each one can also be passed as a command-line flag.

| Variable | Flag | Default | Meaning |
|---|---|---|---|
| `MONGODB_URI` | `--mongodb-uri` | `mongodb://localhost:27017` | MongoDB connection string |
| `MONGODB_DB` | `--db` | `trizeno_batch_certificate` | Database name |
| `PORT` | `--port` | `8001` | HTTP port |
| `HOST` | `--host` | `127.0.0.1` | Interface to listen on (`0.0.0.0` in a container) |

Keep credentials out of the code and out of git. Put them in your shell or in a local `.env` file (already in
`.gitignore`), for example:

```bash
export MONGODB_URI='mongodb+srv://<user>:<password>@<cluster-host>/'
```

A local MongoDB for development:

```bash
docker run -d --name trizeno-mongo -p 27017:27017 mongo:7
```

### 5.3 Start

```bash
python app.py              # use whatever is already in the database
python app.py --seed       # DROP this app's collections, then load the sample data below
```

The service pings MongoDB at start-up and exits with an error if it cannot connect. Data now survives restarts.
`--seed` only touches this app's own collections (and its `counters`) in the configured database.

### Sample data (`--seed`)

| Batch | Farm | fat / snf / bacteria | Certificate | Grade |
|---|---|---|---|---|
| BATCH-0001 | FARM-001 | 4.1 / 8.7 / 45,000 | QC-0001 | A |
| BATCH-0002 | FARM-002 | 3.2 / 8.1 / 210,000 | QC-0002 | B |
| BATCH-0003 | FARM-003 | 2.8 / 7.9 / 520,000 | none yet | (would be REJECTED) |

## 6. API

All requests and responses are JSON. Send `Content-Type: application/json` on `POST`.

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/health` | Liveness check | 200 |
| POST | `/batches` | Record a new milk batch | 201 |
| GET | `/batches` | List all batches | 200 |
| GET | `/batches/{batch_id}` | Get one batch | 200 |
| POST | `/batches/{batch_id}/certificate` | Issue the (single) certificate for a batch | 201 |
| GET | `/certificates` | List all certificates | 200 |
| GET | `/certificates/{certificate_id}` | Get one certificate | 200 |
| GET | `/lineage/batch/{batch_id}` | Batch → its certificate (or `null`) | 200 |
| GET | `/lineage/certificate/{certificate_id}` | Certificate → its batch | 200 |

### GET /health

```json
{ "status": "ok", "app": "trizeno-batch-certificate", "relationship": "one-to-one", "database": "mongodb" }
```

### POST /batches

Request:

```json
{
  "farm_code": "FARM-004",
  "collected_on": "2026-12-03",
  "volume_liters": 450,
  "fat_pct": 3.9,
  "snf_pct": 8.6,
  "bacteria_cfu_per_ml": 80000
}
```

Response `201` (with seed data loaded, the next id is `BATCH-0004`):

```json
{
  "batch_id": "BATCH-0004",
  "farm_code": "FARM-004",
  "collected_on": "2026-12-03",
  "volume_liters": 450.0,
  "fat_pct": 3.9,
  "snf_pct": 8.6,
  "bacteria_cfu_per_ml": 80000,
  "certificate_id": null
}
```

### GET /batches

Response `200`: `{ "batches": [ <Batch>, ... ] }` in creation order.

### GET /batches/{batch_id}

Response `200`: one Batch. `404` if it does not exist.

### POST /batches/{batch_id}/certificate

Request:

```json
{ "inspector": "A. Shah", "issued_on": "2026-12-03" }
```

Response `201`:

```json
{
  "certificate_id": "QC-0004",
  "batch_id": "BATCH-0004",
  "inspector": "A. Shah",
  "issued_on": "2026-12-03",
  "grade": "A"
}
```

Calling it again for the same batch, response `409`:

```json
{
  "error": {
    "code": "already_certified",
    "message": "batch 'BATCH-0004' already has certificate 'QC-0004'"
  }
}
```

### GET /certificates

Response `200`: `{ "certificates": [ <Certificate>, ... ] }` in issue order.

### GET /certificates/{certificate_id}

Response `200`: one Certificate. `404` if it does not exist.

### GET /lineage/batch/{batch_id}

`GET /lineage/batch/BATCH-0001`, response `200`:

```json
{
  "relationship": "one-to-one",
  "batch": {
    "batch_id": "BATCH-0001",
    "farm_code": "FARM-001",
    "collected_on": "2026-12-01",
    "volume_liters": 500.0,
    "fat_pct": 4.1,
    "snf_pct": 8.7,
    "bacteria_cfu_per_ml": 45000,
    "certificate_id": "QC-0001"
  },
  "certificate": {
    "certificate_id": "QC-0001",
    "batch_id": "BATCH-0001",
    "inspector": "R. Iyer",
    "issued_on": "2026-12-01",
    "grade": "A"
  }
}
```

For an uncertified batch (`BATCH-0003` in the seed data), `"certificate"` is `null`.

### GET /lineage/certificate/{certificate_id}

`GET /lineage/certificate/QC-0002`, response `200`:

```json
{
  "relationship": "one-to-one",
  "certificate": {
    "certificate_id": "QC-0002",
    "batch_id": "BATCH-0002",
    "inspector": "R. Iyer",
    "issued_on": "2026-12-02",
    "grade": "B"
  },
  "batch": {
    "batch_id": "BATCH-0002",
    "farm_code": "FARM-002",
    "collected_on": "2026-12-01",
    "volume_liters": 320.0,
    "fat_pct": 3.2,
    "snf_pct": 8.1,
    "bacteria_cfu_per_ml": 210000,
    "certificate_id": "QC-0002"
  }
}
```

## 7. Errors

Every error has the same shape:

```json
{ "error": { "code": "<code>", "message": "<human readable explanation>" } }
```

| Status | Code | When |
|---|---|---|
| 400 | `invalid_json` | Body is not a JSON object |
| 400 | `validation_error` | A field is missing or has the wrong type or range |
| 404 | `not_found` | Unknown batch, certificate or route |
| 405 | `method_not_allowed` | Known path, wrong HTTP method |
| 503 | `database_unavailable` | MongoDB could not be reached or returned an error |
| 409 | `already_certified` | The batch already has a certificate |
| 422 | `invalid_date` | `issued_on` is before the batch's `collected_on` |

## 8. Example session with curl

```bash
python app.py --seed &
curl -s localhost:8001/lineage/batch/BATCH-0003
curl -s -X POST localhost:8001/batches/BATCH-0003/certificate \
     -H 'Content-Type: application/json' \
     -d '{"inspector":"A. Shah","issued_on":"2026-12-02"}'      # grade REJECTED
curl -s localhost:8001/lineage/certificate/QC-0003
```

## 9. Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m unittest -v
```

By default the tests run against `mongomock`, an in-memory stand-in for MongoDB, so no server is needed.
To run the same tests against a real MongoDB, set `TRIZENO_TEST_MONGODB_URI`. The tests then use the database
`trizeno_batch_certificate_test`, reset it before each test and drop it at the end; they never touch `trizeno_batch_certificate`.

```bash
TRIZENO_TEST_MONGODB_URI='mongodb://localhost:27017' python -m unittest -v
```

## 10. Files

| File | Purpose |
|---|---|
| `app.py` | The whole service: HTTP plumbing, MongoDB store, domain rules, routes, seed data |
| `test_app.py` | `unittest` suite (mongomock by default, real MongoDB optional) |
| `requirements.txt` | Runtime dependency (`pymongo`) |
| `requirements-dev.txt` | Test dependency (`mongomock`) |
| `README.md` | This document |
