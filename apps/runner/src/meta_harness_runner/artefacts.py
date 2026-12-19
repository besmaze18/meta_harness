"""Where the runner keeps evidence and transcripts. Keys carry run, stage and
attempt, so a repeated job overwrites its own artefacts only (invariant 6)."""

from pathlib import Path
from typing import Any, Protocol

import boto3
from botocore.config import Config


def artefact_key(run_id: str, stage: str, attempt: int, name: str) -> str:
    return f"runs/{run_id}/{stage}/{attempt}/{name}"


class ArtefactStore(Protocol):
    def put(self, key: str, body: bytes, content_type: str) -> str:
        """Store the bytes and return their URI."""
        ...


class S3ArtefactStore:
    def __init__(
        self, endpoint_url: str, access_key: str, secret_key: str, bucket: str, region: str
    ) -> None:
        self._bucket = bucket
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 3}),
        )

    def put(self, key: str, body: bytes, content_type: str) -> str:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=body, ContentType=content_type)
        return f"s3://{self._bucket}/{key}"


class DirArtefactStore:
    """Files under a directory. For tests and single-machine trials."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def put(self, key: str, body: bytes, content_type: str) -> str:
        path = self._root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path.as_uri()
