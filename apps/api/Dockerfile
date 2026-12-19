# Build context is the repository root.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/api/src apps/api/src
COPY apps/orchestrator/pyproject.toml apps/orchestrator/pyproject.toml
COPY apps/orchestrator/src apps/orchestrator/src
COPY apps/runner/pyproject.toml apps/runner/pyproject.toml
COPY apps/runner/src apps/runner/src
COPY packages/contract/pyproject.toml packages/contract/pyproject.toml
COPY packages/contract/src packages/contract/src
RUN uv sync --frozen --no-dev --no-editable --package meta-harness-api

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN useradd --system --uid 10001 --no-create-home api
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "--factory", "meta_harness_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
