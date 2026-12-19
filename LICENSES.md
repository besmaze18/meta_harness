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
| anthropic | Apache-2.0 | runtime |
| anyio | MIT | runtime |
| asyncpg | Apache-2.0 | runtime |
| boto3 | Apache-2.0 | runtime |
| botocore | Apache-2.0 | runtime |
| certifi | MPL-2.0 | runtime |
| cffi | MIT-0 | runtime |
| charset-normalizer | MIT | runtime |
| click | BSD-3-Clause | runtime |
| colorama | BSD-3-Clause | dev |
| cryptography | Apache-2.0 OR BSD-3-Clause | runtime |
| distro | Apache-2.0 | runtime |
| docstring-parser | MIT | runtime |
| fastapi | MIT | runtime |
| h11 | MIT | runtime |
| httpcore | BSD-3-Clause | runtime |
| httpcore2 | BSD-3-Clause | runtime |
| httpx | BSD-3-Clause | runtime |
| httpx2 | BSD-3-Clause | runtime |
| httpx2-jsfetch | BSD-3-Clause | runtime |
| idna | BSD-3-Clause | runtime |
| iniconfig | MIT | dev |
| jiter | MIT | runtime |
| jmespath | MIT | runtime |
| jsonpatch | BSD-3-Clause | runtime |
| jsonpointer | BSD-3-Clause | runtime |
| langchain-core | MIT | runtime |
| langchain-protocol | MIT | runtime |
| langgraph | MIT | runtime |
| langgraph-checkpoint | MIT | runtime |
| langgraph-prebuilt | MIT | runtime |
| langgraph-sdk | MIT | runtime |
| langsmith | MIT | runtime |
| meteorjson | MPL-2.0 AND (Apache-2.0 OR MIT) | runtime |
| nodeenv | BSD-3-Clause | dev |
| opentelemetry-api | Apache-2.0 | runtime |
| ormsgpack | Apache-2.0 OR MIT | runtime |
| packaging | Apache-2.0 OR BSD-2-Clause | runtime |
| pluggy | MIT | dev |
| pycparser | BSD-3-Clause | runtime |
| pydantic | MIT | runtime |
| pydantic-core | MIT | runtime |
| pygments | BSD-2-Clause | dev |
| pyright | MIT | dev |
| pytest | MIT | dev |
| pytest-asyncio | Apache-2.0 | dev |
| python-dateutil | BSD-3-Clause | runtime |
| pyyaml | MIT | runtime |
| requests | Apache-2.0 | runtime |
| requests-toolbelt | Apache-2.0 | runtime |
| ruff | MIT | dev |
| s3transfer | Apache-2.0 | runtime |
| sniffio | Apache-2.0 OR MIT | runtime |
| starlette | BSD-3-Clause | runtime |
| tenacity | Apache-2.0 | runtime |
| truststore | MIT | runtime |
| typing-extensions | PSF-2.0 | runtime |
| typing-inspection | MIT | runtime |
| tzdata | Apache-2.0 | runtime |
| urllib3 | MIT | runtime |
| uuid-utils | BSD-3-Clause | runtime |
| uvicorn | BSD-3-Clause | runtime |
| websockets | BSD-3-Clause | runtime |
| xxhash | BSD-2-Clause | runtime |
| zstandard | BSD-3-Clause | runtime |

## Accepted exceptions

Packages whose licence is outside the permitted list. Each needs the owner's agreement.

| Package | Licence | Why it is accepted |
|---|---|---|
| typing-extensions | PSF-2.0 | Permissive, BSD-style; required by FastAPI and Pydantic. Owner to confirm |
| certifi | MPL-2.0 | CA certificate bundle, required by the HTTP clients that LangGraph's dependencies pull in; used unmodified. Owner to confirm |
| cffi | MIT-0 | MIT without the attribution clause, so more permissive than MIT; required by `cryptography`, which encrypts stored credentials. Owner to confirm |
| meteorjson | MPL-2.0 AND (Apache-2.0 OR MIT) | JSON library required by LangGraph's client packages; used unmodified. Owner to confirm |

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
| Docker CLI | Apache-2.0 | In the runner image; starts and removes sandbox containers |
| docker-socket-proxy | Apache-2.0 | Compose stack only; limits the runner to container calls on the Docker socket |
| Python image | PSF-2.0 | The local sandbox image and the base of the api and runner images (Debian packages inside carry their own licences) |
| git | GPL-2.0 | In the runner image, run as a separate program to clone and push; not linked into our code. Outside the permitted list. Owner to confirm, or the runner moves to a permissively licensed git library |
