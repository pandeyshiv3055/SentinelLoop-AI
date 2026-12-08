"""Pluggable object storage for archived evidence. Local is the default and a no-op."""
import os
from typing import Optional

from backend.ai.vision import resolve_storage_path
from backend.config import get_settings


class LocalStorage:
    name = "local"

    def put(self, local_path: str, key: str) -> str:
        # Files already live under storage/ and are served by the existing /storage mount.
        root = os.path.abspath("storage")
        full = os.path.abspath(local_path)
        if full.startswith(root + os.sep):
            return "/storage/" + os.path.relpath(full, root).replace("\\", "/")
        return full

    def signed_url(self, key: str, ttl: int = 3600) -> str:
        return "/storage/" + key.lstrip("/")


class S3Storage:
    """S3 / MinIO via boto3 (optional dependency)."""

    name = "s3"

    def __init__(self, client=None, bucket: Optional[str] = None):
        settings = get_settings()
        self.bucket = bucket or settings.S3_BUCKET
        if not self.bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if client is None:
            import boto3

            client = boto3.client("s3", endpoint_url=settings.S3_ENDPOINT_URL or None)
        self.client = client

    def put(self, local_path: str, key: str) -> str:
        self.client.upload_file(local_path, self.bucket, key)
        return f"s3://{self.bucket}/{key}"

    def signed_url(self, key: str, ttl: int = 3600) -> str:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=ttl
        )


def get_storage():
    if get_settings().STORAGE_BACKEND.lower() == "s3":
        return S3Storage()
    return LocalStorage()


__all__ = ["LocalStorage", "S3Storage", "get_storage", "resolve_storage_path"]
