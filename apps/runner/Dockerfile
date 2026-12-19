# Build context is the repository root.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/orchestrator/pyproject.toml apps/orchestrator/pyproject.toml
COPY apps/runner/pyproject.toml apps/runner/pyproject.toml
COPY apps/runner/src apps/runner/src
COPY packages/contract/pyproject.toml packages/contract/pyproject.toml
COPY packages/contract/src packages/contract/src
RUN uv sync --frozen --no-dev --no-editable --package meta-harness-runner

# The Docker command-line client only; the daemon is reached through a proxy.
FROM docker:29-cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439 AS docker-cli

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
# The runner and its sandboxes share this user, so each can read the other's files.
RUN useradd --system --uid 10001 --no-create-home runner \
    && mkdir -p /var/lib/meta-harness/jobs /var/lib/meta-harness/repos \
    && chown -R 10001:10001 /var/lib/meta-harness
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001
CMD ["python", "-m", "meta_harness_runner"]
