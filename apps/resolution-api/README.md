# resolution-api

C2PA Soft Binding Resolution API — lookup, store, and manage C2PA manifests and their soft-binding associations. Implements the [C2PA Soft Binding Resolution API spec (v2.4)](https://spec.c2pa.org/specifications/specifications/2.4/softbinding/Decoupled.html).

For the full stack (compose, ingestion-api, plugins) see the [top-level README](../../README.md).

## Run

```bash
pip install -e ".[dev]"
resolution-api              # uvicorn on port 8000
```

Requires MongoDB running on `MONGODB_URL` (defaults to `mongodb://localhost:27017`).

Swagger UI: `http://localhost:8000/docs`

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/matches/byBinding` | Look up manifests by soft binding value (base64) |
| POST | `/matches/byBinding` | Same, for large binding values |
| POST | `/matches/byContent` | Upload file, detect watermark, return matches |
| POST | `/matches/byReference` | Fetch file by HTTPS URL, detect, return matches |
| GET | `/manifests/{id}` | Download a C2PA manifest store |
| POST | `/manifests` | Store a manifest (body: raw `application/c2pa` bytes) |
| DELETE | `/manifests/{id}` | Delete manifest + associated bindings |
| POST | `/bindings` | Associate a binding value with a manifest |
| PUT | `/bindings` | Update an existing binding association |
| DELETE | `/bindings` | Remove a binding association |
| GET | `/services/supportedAlgorithms` | List registered algorithms |
| GET | `/health` | Liveness probe |
| GET | `/ready` | Readiness probe (checks MongoDB + algorithm count) |

## MongoDB collections

All in the `c2pa` database by default (configurable via `MONGODB_DATABASE`):

| Collection | Purpose |
|------------|---------|
| `manifests` | One doc per stored manifest: ID + GCS object name (`manifestStoreObject`), or GridFS file refs for older records |
| `soft_bindings` | Binding lookups: `{alg, value, manifestId}` |
| `supported_algorithms` | Algorithm catalog: `{alg, type, bindingBits, mediaTypes, url}` |
| `manifest_blobs.*` | GridFS bucket for raw manifest bytes (only without `MANIFEST_BLOBS_GCS_BUCKET`) |

## Config

Settings: `src/resolution_api/core/config.py`. Override via env vars or `.env`.

| Variable | Default | Description |
|----------|---------|-------------|
| `MONGODB_URL` | `mongodb://localhost:27017` | MongoDB connection string |
| `API_KEY` | _(empty)_ | Required as `X-API-Key` on `POST/DELETE /manifests` and `POST/PUT /bindings`. Empty leaves them open; set it in any deployment |
| `MONGODB_DATABASE` | `c2pa` | MongoDB database name |
| `MANIFESTS_COLLECTION` | `manifests` | Stored manifest metadata collection |
| `SOFT_BINDINGS_COLLECTION` | `soft_bindings` | Binding lookup collection |
| `SUPPORTED_ALGORITHMS_COLLECTION` | `supported_algorithms` | Shared plugin catalog collection |
| `MANIFEST_BLOBS_GCS_BUCKET` | _(empty)_ | GCS bucket for manifest bytes (`manifests/<manifestId>.c2pa`). Empty stores new manifests in GridFS (local development) |
| `MANIFEST_BLOBS_GRIDFS` | `true` | Read and delete manifests stored in GridFS. Set `false` on Firestore with MongoDB compatibility, which has no GridFS |
| `MANIFEST_BLOBS_BUCKET` | `manifest_blobs` | GridFS bucket name for those manifests |
| `LOG_LEVEL` | `INFO` | Logging level |
| `LOG_JSON` | `false` | JSON-formatted log output |

## Scripts

```bash
# Seed sample manifests + bindings for local testing (destructive — wipes existing data)
ALLOW_DESTRUCTIVE_INIT=true resolution-init-db
```

## Tests

```bash
pytest -q
```

All tests use mocked MongoDB (no live connection needed):

- `test_query.py` — `/matches/byBinding`, `/matches/byContent`, `/matches/byReference`
- `test_store.py` — `POST /bindings`, `POST /manifests`, `DELETE /manifests/{id}`
- `test_fetch.py` — `GET /manifests/{id}`, receipt endpoints
- `test_service.py` — `/services/supportedAlgorithms`
- `test_routes.py` — route registration smoke tests
