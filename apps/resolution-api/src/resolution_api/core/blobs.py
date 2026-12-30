"""
Manifest store blobs.

New manifest stores go to a GCS bucket (``MANIFEST_BLOBS_GCS_BUCKET``) as
``manifests/<manifestId>.c2pa``; the manifest record keeps the object name in
``manifestStoreObject``. Firestore with MongoDB compatibility, which replaces
MongoDB Atlas, has no GridFS.

Records written before the move point at GridFS files
(``manifestStoreFileId`` / ``activeManifestFileId``). They are still read and
deleted through GridFS while ``MANIFEST_BLOBS_GRIDFS`` is on, so the same code
runs against Atlas before the data is copied. On Firestore it is off: the
copy rewrites every record to a GCS object.

Without a GCS bucket (local development, tests), new blobs go to GridFS as
before.
"""
from __future__ import annotations

import asyncio
import io
import logging
from typing import Any, Protocol

from google.api_core import exceptions as gcs_exceptions

logger = logging.getLogger(__name__)

GCS_FIELD = "manifestStoreObject"
GRIDFS_FIELDS = ("manifestStoreFileId", "activeManifestFileId")


class _Bucket(Protocol):
    """The part of ``google.cloud.storage.Bucket`` used here."""

    def blob(self, name: str) -> Any: ...


def object_name(manifest_id: str) -> str:
    return f"manifests/{manifest_id}.c2pa"


class ManifestBlobs:
    def __init__(self, *, gcs_bucket: _Bucket | None, gridfs: Any | None) -> None:
        self._gcs = gcs_bucket
        self._fs = gridfs

    async def put(self, manifest_id: str, data: bytes) -> dict[str, Any]:
        """Store the manifest store bytes; return the fields for the manifest record."""
        if self._gcs is not None:
            name = object_name(manifest_id)
            blob = self._gcs.blob(name)
            await asyncio.to_thread(
                blob.upload_from_string, data, content_type="application/c2pa"
            )
            return {GCS_FIELD: name}
        if self._fs is None:
            raise RuntimeError("No manifest blob store configured")
        # Legacy layout: the store bytes are duplicated into both slots
        # (extracting the active manifest separately is still a TODO).
        store_id = await self._fs.upload_from_stream(f"{manifest_id}.store", data)
        active_id = await self._fs.upload_from_stream(f"{manifest_id}.active", data)
        return {"manifestStoreFileId": store_id, "activeManifestFileId": active_id}

    async def get(self, doc: dict[str, Any]) -> bytes | None:
        """Return the manifest store bytes for a record, or None if it has none."""
        name = doc.get(GCS_FIELD)
        if name:
            if self._gcs is None:
                raise RuntimeError("Record points at GCS but no bucket is configured")
            try:
                return await asyncio.to_thread(self._gcs.blob(name).download_as_bytes)
            except gcs_exceptions.NotFound:
                logger.error("Manifest %s: GCS object %s is missing", doc.get("_id"), name)
                return None
        file_id = doc.get("manifestStoreFileId")
        if file_id is None:
            return None
        if self._fs is None:
            logger.error("Manifest %s still points at GridFS, which is disabled", doc.get("_id"))
            return None
        buffer = io.BytesIO()
        await self._fs.download_to_stream(file_id, buffer)
        return buffer.getvalue()

    async def delete(self, doc: dict[str, Any]) -> None:
        """Best-effort removal of every blob a record points at."""
        name = doc.get(GCS_FIELD)
        if name and self._gcs is not None:
            try:
                await asyncio.to_thread(self._gcs.blob(name).delete)
            except Exception:
                logger.warning("Could not delete GCS object %s", name, exc_info=True)
        if self._fs is not None:
            for key in GRIDFS_FIELDS:
                file_id = doc.get(key)
                if file_id is not None:
                    try:
                        await self._fs.delete(file_id)
                    except Exception:
                        pass
