from __future__ import annotations

import asyncio
import io
import uuid

import boto3
from botocore.config import Config

from app.core.config import settings
from app.core.tenant import current_tenant


class Storage:
    """Thin wrapper over an S3-compatible store. Blocking calls run in a thread."""

    def __init__(self) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        self.bucket = settings.s3_bucket

    async def ensure_bucket(self) -> None:
        def _run() -> None:
            try:
                self._client.head_bucket(Bucket=self.bucket)
            except Exception:
                self._client.create_bucket(Bucket=self.bucket)

        await asyncio.to_thread(_run)

    async def put_bytes(self, key: str, data: bytes, content_type: str = "") -> None:
        extra = {"ContentType": content_type} if content_type else {}
        await asyncio.to_thread(
            self._client.put_object, Bucket=self.bucket, Key=key, Body=data, **extra
        )

    async def get_bytes(self, key: str) -> bytes:
        def _run() -> bytes:
            obj = self._client.get_object(Bucket=self.bucket, Key=key)
            return obj["Body"].read()

        return await asyncio.to_thread(_run)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self.bucket, Key=key)

    async def delete_prefix(self, prefix: str) -> int:
        """Remove every object under one prefix and return the count."""

        def _run() -> int:
            removed = 0
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                if keys:
                    self._client.delete_objects(
                        Bucket=self.bucket, Delete={"Objects": keys}
                    )
                    removed += len(keys)
            return removed

        return await asyncio.to_thread(_run)

    def stream(self, key: str) -> tuple[object, int]:
        """Return the S3 body and size. Used by the authenticated file endpoint."""
        obj = self._client.get_object(Bucket=self.bucket, Key=key)
        return obj["Body"], int(obj.get("ContentLength") or 0)


def document_key(document_id: uuid.UUID, filename: str) -> str:
    """The object key of one file, under its tenant.

    The tenant must be known: a key without one could point at another
    company's file. The caller runs inside a tenant scope.
    """
    tenant_id = current_tenant()
    if tenant_id is None:
        raise RuntimeError("A document key needs the tenant of the current request.")
    safe = filename.replace("/", "_").replace("\\", "_")[:200]
    return f"tenants/{tenant_id}/documents/{document_id}/{safe}"


def new_document_id() -> uuid.UUID:
    return uuid.uuid4()


def as_bytes(data: str) -> io.BytesIO:
    return io.BytesIO(data.encode("utf-8"))
