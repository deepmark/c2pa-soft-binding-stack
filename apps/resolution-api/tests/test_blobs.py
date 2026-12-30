"""Manifest blobs in GCS (core/blobs.py), through the routes and directly."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from google.api_core import exceptions as gcs_exceptions

from resolution_api.core.blobs import ManifestBlobs, object_name

MANIFEST_ID = "urn:c2pa:gcs-manifest"


class FakeBlob:
    def __init__(self, bucket: FakeBucket, name: str) -> None:
        self._bucket = bucket
        self.name = name

    def upload_from_string(self, data, content_type=None):
        self._bucket.objects[self.name] = (bytes(data), content_type)

    def download_as_bytes(self):
        try:
            return self._bucket.objects[self.name][0]
        except KeyError:
            raise gcs_exceptions.NotFound(self.name) from None

    def delete(self):
        if self._bucket.objects.pop(self.name, None) is None:
            raise gcs_exceptions.NotFound(self.name)


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str | None]] = {}

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)


@pytest.fixture()
def mock_gcs_bucket():
    return FakeBucket()


class TestRoutesWithGcs:
    async def test_push_writes_gcs_object_and_record(
        self, client, mock_manifests_col, mock_fs, mock_gcs_bucket
    ):
        with patch(
            "resolution_api.routers.store._extract_manifest_id",
            return_value=MANIFEST_ID,
        ):
            resp = await client.post(
                "/manifests",
                content=b"C2PA-BYTES",
                headers={"Content-Type": "application/c2pa"},
            )
        assert resp.status_code == 200
        name = object_name(MANIFEST_ID)
        assert mock_gcs_bucket.objects[name] == (b"C2PA-BYTES", "application/c2pa")
        mock_manifests_col.insert_one.assert_awaited_once_with(
            {"_id": MANIFEST_ID, "manifestStoreObject": name}
        )
        mock_fs.upload_from_stream.assert_not_awaited()

    async def test_fetch_reads_gcs_object(self, client, mock_manifests_col, mock_gcs_bucket):
        name = object_name(MANIFEST_ID)
        mock_gcs_bucket.objects[name] = (b"C2PA-BYTES", "application/c2pa")
        mock_manifests_col.find_one.return_value = {
            "_id": MANIFEST_ID,
            "manifestStoreObject": name,
        }
        resp = await client.get(f"/manifests/{MANIFEST_ID}")
        assert resp.status_code == 200
        assert resp.content == b"C2PA-BYTES"

    async def test_fetch_missing_gcs_object_is_404(self, client, mock_manifests_col):
        mock_manifests_col.find_one.return_value = {
            "_id": MANIFEST_ID,
            "manifestStoreObject": object_name(MANIFEST_ID),
        }
        resp = await client.get(f"/manifests/{MANIFEST_ID}")
        assert resp.status_code == 404

    async def test_fetch_legacy_gridfs_record_still_works(
        self, client, mock_manifests_col, mock_fs
    ):
        mock_manifests_col.find_one.return_value = {
            "_id": MANIFEST_ID,
            "manifestStoreFileId": "grid-store-1",
            "activeManifestFileId": "grid-active-1",
        }

        async def fake_download(file_id, buffer):
            buffer.write(b"OLD-BYTES")

        mock_fs.download_to_stream.side_effect = fake_download
        resp = await client.get(f"/manifests/{MANIFEST_ID}")
        assert resp.status_code == 200
        assert resp.content == b"OLD-BYTES"

    async def test_delete_removes_gcs_object(
        self, client, mock_manifests_col, mock_bindings_col, mock_gcs_bucket
    ):
        name = object_name(MANIFEST_ID)
        mock_gcs_bucket.objects[name] = (b"C2PA-BYTES", "application/c2pa")
        mock_manifests_col.find_one.return_value = {
            "_id": MANIFEST_ID,
            "manifestStoreObject": name,
        }
        resp = await client.delete(f"/manifests/{MANIFEST_ID}")
        assert resp.status_code == 204
        assert name not in mock_gcs_bucket.objects
        mock_manifests_col.delete_one.assert_awaited_once()
        mock_bindings_col.delete_many.assert_awaited_once()


class TestManifestBlobsWithoutGridfs:
    """Firestore setup: GCS only, MANIFEST_BLOBS_GRIDFS=false."""

    async def test_legacy_record_returns_none(self):
        blobs = ManifestBlobs(gcs_bucket=FakeBucket(), gridfs=None)
        assert await blobs.get({"_id": MANIFEST_ID, "manifestStoreFileId": "x"}) is None

    async def test_delete_missing_object_does_not_raise(self):
        blobs = ManifestBlobs(gcs_bucket=FakeBucket(), gridfs=None)
        await blobs.delete({"_id": MANIFEST_ID, "manifestStoreObject": "manifests/nope.c2pa"})

    async def test_put_without_any_store_raises(self):
        blobs = ManifestBlobs(gcs_bucket=None, gridfs=None)
        with pytest.raises(RuntimeError):
            await blobs.put(MANIFEST_ID, b"x")
