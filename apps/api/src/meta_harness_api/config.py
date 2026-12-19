"""Settings read from the environment. Credentials stay in the control plane."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str  # the runtime role the service connects as
    migration_database_url: str  # the owner role, used only to migrate
    runtime_db_role: str | None  # granted its rights after migrating, when set
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_region: str
    branding_file: str
    workflow_file: str
    projects_file: str
    job_queue: str
    secrets_key: str | None

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        database_url = env.get(
            "DATABASE_URL", "postgresql://harness_app:harness-app@localhost:5432/harness"
        )
        return cls(
            database_url=database_url,
            migration_database_url=env.get("MIGRATION_DATABASE_URL", database_url),
            runtime_db_role=env.get("RUNTIME_DB_ROLE") or None,
            s3_endpoint_url=env.get("S3_ENDPOINT_URL", "http://localhost:8333"),
            s3_access_key=env.get("S3_ACCESS_KEY", "harness"),
            s3_secret_key=env.get("S3_SECRET_KEY", "harness-secret"),
            s3_bucket=env.get("S3_BUCKET", "artefacts"),
            s3_region=env.get("S3_REGION", "us-east-1"),
            branding_file=env.get("BRANDING_FILE", "factory/branding.yaml"),
            workflow_file=env.get("WORKFLOW_FILE", "factory/workflows/feature.yaml"),
            projects_file=env.get("PROJECTS_FILE", "factory/projects.yaml"),
            job_queue=env.get("RUNNER_QUEUE", "default"),
            secrets_key=env.get("SECRETS_KEY") or None,
        )
