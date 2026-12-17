"""Settings read from the environment. Credentials stay in the control plane."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_region: str
    branding_file: str

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            database_url=env.get(
                "DATABASE_URL", "postgresql://harness:harness@localhost:5432/harness"
            ),
            s3_endpoint_url=env.get("S3_ENDPOINT_URL", "http://localhost:8333"),
            s3_access_key=env.get("S3_ACCESS_KEY", "harness"),
            s3_secret_key=env.get("S3_SECRET_KEY", "harness-secret"),
            s3_bucket=env.get("S3_BUCKET", "artefacts"),
            s3_region=env.get("S3_REGION", "us-east-1"),
            branding_file=env.get("BRANDING_FILE", "factory/branding.yaml"),
        )
