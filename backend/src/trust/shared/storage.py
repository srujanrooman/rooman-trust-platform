"""S3-compatible object store port + boto3 adapter (MinIO locally). Tenant-prefixed keys."""

from __future__ import annotations

import uuid
from typing import Any, Protocol

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from trust.shared.settings import Settings, get_settings


def tenant_key(tenant_id: uuid.UUID, object_id: str) -> str:
    """All object keys are prefixed by tenant. Callers must never build keys by hand."""
    if "/" in object_id or ".." in object_id:
        raise ValueError("invalid object id")
    return f"{tenant_id}/{object_id}"


class ObjectStorePort(Protocol):
    quarantine: str
    released: str

    def put(self, bucket: str, key: str, data: bytes) -> None: ...
    def get(self, bucket: str, key: str) -> bytes: ...
    def delete(self, bucket: str, key: str) -> None: ...


class InMemoryObjectStore:
    """Test double with the same contract as the S3 adapter."""

    def __init__(self) -> None:
        self.quarantine = "quarantine"
        self.released = "released"
        self.objects: dict[tuple[str, str], bytes] = {}

    def put(self, bucket: str, key: str, data: bytes) -> None:
        self.objects[(bucket, key)] = data

    def get(self, bucket: str, key: str) -> bytes:
        return self.objects[(bucket, key)]

    def delete(self, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)


class ObjectStore:
    def __init__(self, settings: Settings | None = None) -> None:
        s = settings or get_settings()
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url,
            aws_access_key_id=s.s3_access_key.get_secret_value(),
            aws_secret_access_key=s.s3_secret_key.get_secret_value(),
            config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
            region_name="us-east-1",
        )
        self.quarantine = s.s3_bucket_quarantine
        self.released = s.s3_bucket_released

    def ensure_bucket(self, bucket: str) -> None:
        try:
            self._client.head_bucket(Bucket=bucket)
        except ClientError:
            self._client.create_bucket(Bucket=bucket)

    def put(self, bucket: str, key: str, data: bytes) -> None:
        self._client.put_object(Bucket=bucket, Key=key, Body=data)

    def get(self, bucket: str, key: str) -> bytes:
        body: bytes = self._client.get_object(Bucket=bucket, Key=key)["Body"].read()
        return body

    def delete(self, bucket: str, key: str) -> None:
        self._client.delete_object(Bucket=bucket, Key=key)
