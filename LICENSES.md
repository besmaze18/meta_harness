# Dependency licence register

Permitted licences: MIT, Apache-2.0, BSD (2- and 3-clause) and PostgreSQL. Every package in
`uv.lock`, and every Node package that ships in the portal bundle, needs a row here; `tools/check_licences.py` fails CI when a row is missing, a
licence is not permitted, or a denied package appears. Scope `dev` means the package is used
to build and test and is not in a shipped image.

Denied outright: `langgraph-api` and `langgraph-runtime-inmem` (the LangGraph Agent Server,
Elastic License 2.0). From LangGraph, only the `langgraph` library and its Postgres
checkpointer may be imported.

## Python packages

| Package | Licence | Scope |
|---|---|---|
| annotated-doc | MIT | runtime |
| annotated-types | MIT | runtime |
| anyio | MIT | runtime |
| asyncpg | Apache-2.0 | runtime |
| boto3 | Apache-2.0 | runtime |
| botocore | Apache-2.0 | runtime |
| certifi | MPL-2.0 | dev |
| click | BSD-3-Clause | runtime |
| colorama | BSD-3-Clause | dev |
| fastapi | MIT | runtime |
| h11 | MIT | runtime |
| httpcore | BSD-3-Clause | dev |
| httpx | BSD-3-Clause | dev |
| idna | BSD-3-Clause | runtime |
| iniconfig | MIT | dev |
| jmespath | MIT | runtime |
| nodeenv | BSD-3-Clause | dev |
| opentelemetry-api | Apache-2.0 | runtime |
| packaging | Apache-2.0 OR BSD-2-Clause | dev |
| pluggy | MIT | dev |
| pydantic | MIT | runtime |
| pydantic-core | MIT | runtime |
| pygments | BSD-2-Clause | dev |
| pyyaml | MIT | runtime |
| pyright | MIT | dev |
| pytest | MIT | dev |
| pytest-asyncio | Apache-2.0 | dev |
| python-dateutil | BSD-3-Clause | runtime |
| ruff | MIT | dev |
| s3transfer | Apache-2.0 | runtime |
| starlette | BSD-3-Clause | runtime |
| typing-extensions | PSF-2.0 | runtime |
| typing-inspection | MIT | runtime |
| tzdata | Apache-2.0 | runtime |
| urllib3 | MIT | runtime |
| uvicorn | BSD-3-Clause | runtime |

## Accepted exceptions

Packages whose licence is outside the permitted list. Each needs the owner's agreement.

| Package | Licence | Why it is accepted |
|---|---|---|
| typing-extensions | PSF-2.0 | Permissive, BSD-style; required by FastAPI and Pydantic. Owner to confirm |
| certifi | MPL-2.0 | Test-only (pulled in by the HTTP test client), used unmodified, not in a shipped image. Owner to confirm |

## Node packages

Packages that ship in the portal bundle. Build-only packages are checked from the licence
recorded in `apps/portal/package-lock.json` and need no row.

| Package | Licence | Scope |
|---|---|---|
| react | MIT | runtime |
| react-dom | MIT | runtime |
| scheduler | MIT | runtime |

## Build-tool licence exceptions

Licences accepted for build-only Node packages, which never reach a shipped bundle or image.
Each needs the owner's agreement.

| Licence | Why it is accepted |
|---|---|
| ISC | Permissive, equivalent to MIT; `picocolors`, used by the bundler. Owner to confirm |
| MPL-2.0 | `lightningcss`, the bundler's CSS minifier; used unmodified at build time. Owner to confirm |

## Services and images

| Component | Licence | Used for |
|---|---|---|
| PostgreSQL | PostgreSQL | Ledger, checkpoints, projects |
| SeaweedFS | Apache-2.0 | S3-compatible object store in the Compose stack (MinIO and Garage are AGPL) |
| nginx | BSD-2-Clause | Serves the portal and proxies the api |
| Node.js | MIT | Builds the portal; not in a shipped image |
