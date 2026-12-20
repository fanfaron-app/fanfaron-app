import io
from datetime import UTC, datetime
from unittest import mock
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from botocore.exceptions import ClientError
from fastapi_storages import FileSystemStorage
from fastapi_storages.s3 import S3Storage
from moto import mock_aws

from fanfaron.services import storage as storage_module
from fanfaron.services.storage import Storage, SyncStorage, avatar_url, logo_url


@pytest.fixture(autouse=True)
def _aws_region(monkeypatch):
    """boto3 needs a region even under moto."""
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")


def test_local_roundtrip(tmp_path):
    """A file saved on disk can be read, measured, linked under /uploads and deleted."""
    store = SyncStorage(
        FileSystemStorage(path=str(tmp_path)), local_url_prefix="/uploads"
    )

    key = store.save(b"hello", "note-1.txt")

    assert key == "note-1.txt"
    assert store.url("note-1.txt") == "/uploads/note-1.txt"
    assert store.size("note-1.txt") == 5
    with store.open("note-1.txt") as handle:
        assert handle.read() == b"hello"

    store.delete("note-1.txt")
    assert not (tmp_path / "note-1.txt").exists()


@pytest.mark.asyncio
async def test_async_roundtrip(tmp_path):
    """The async access stores, reads, measures and deletes like the blocking
    one."""
    store = Storage(FileSystemStorage(path=str(tmp_path)), local_url_prefix="/uploads")

    key = await store.save(b"hello", "note-1.txt")

    assert key == "note-1.txt"
    assert store.url(key) == "/uploads/note-1.txt"
    assert await store.size(key) == 5
    assert await store.read(key) == b"hello"
    await store.delete(key)
    assert not (tmp_path / "note-1.txt").exists()


def test_local_delete_missing_is_noop(tmp_path):
    """Deleting a file that is not on disk does nothing."""
    store = SyncStorage(
        FileSystemStorage(path=str(tmp_path)), local_url_prefix="/uploads"
    )

    store.delete("never-existed.txt")  # must not raise


def test_the_two_local_stores_do_not_share_a_place():
    """Dev keeps the two stores apart, as the two buckets are in production.

    Neither is access-controlled here — there is no signature to check without
    Garage — so this proves nothing about the guard. It proves that a route
    reaching for the wrong facade puts the file somewhere else and serves it
    from somewhere else, which is a mistake a test can see. While both stores
    shared a directory and a URL prefix, every such mix-up passed locally and
    surfaced only once deployed.
    """
    public, private = storage_module._build()

    assert public.sync._local_url_prefix != private.sync._local_url_prefix
    assert public.sync._backend._path != private.sync._backend._path


@mock_aws
def test_public_s3_uses_custom_domain():
    """A public S3 file links through the custom domain."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(S3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"
        AWS_S3_CUSTOM_DOMAIN = "media.example.test"

    store = SyncStorage(_Public(), local_url_prefix=None)

    key = store.save(b"data", "logo-1.png")

    assert key == "logo-1.png"
    assert store.url("logo-1.png") == "https://media.example.test/logo-1.png"
    assert store.size("logo-1.png") == 4
    store.delete("logo-1.png")  # idempotent, must not raise


@mock_aws
def test_public_s3_url_is_https_even_without_ssl_transport():
    """The media URL must not follow the flag that reaches Garage.

    Deployment sets S3_USE_SSL=false because the API talks to Garage in the
    clear over the container network. fastapi-storages derives the public
    scheme from that same flag, so every image and PDF was handed to the
    browser as http and blocked by a CSP that names https.
    """
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._PublicS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"
        AWS_S3_CUSTOM_DOMAIN = "media.example.test"
        AWS_S3_USE_SSL = False

    store = SyncStorage(_Public(), local_url_prefix=None)
    store.save(b"data", "logo-1.png")

    assert store.url("logo-1.png") == "https://media.example.test/logo-1.png"


@mock_aws
def test_public_s3_without_custom_domain_falls_back_to_the_endpoint():
    """No media domain: the base class decides, scheme included."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._PublicS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"
        AWS_S3_CUSTOM_DOMAIN = ""

    store = SyncStorage(_Public(), local_url_prefix=None)
    store.save(b"data", "logo-2.png")

    assert "logo-2.png" in store.url("logo-2.png")


@mock_aws
def test_private_s3_returns_presigned_url():
    """A private S3 file gets a signed URL."""
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    class _Private(S3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"
        AWS_S3_SIGNATURE_VERSION = "s3v4"  # matches prod (_SharedS3)
        AWS_QUERYSTRING_AUTH = True

    store = SyncStorage(_Private(), local_url_prefix=None)

    store.save(b"receipt", "expense-1.pdf")
    url = store.url("expense-1.pdf")

    assert "expense-1.pdf" in url
    assert "X-Amz-Signature" in url  # presigned, not a bare public URL


@mock_aws
def test_private_s3_signs_for_the_host_a_browser_can_reach(monkeypatch):
    """A receipt URL must name the public host, not the one inside the pod.

    Deployment points the API at Garage by its container name, and a SigV4
    signature covers the host it was made for — so URLs built from that name
    resolve nowhere from a phone and cannot be repaired by swapping the host
    afterwards without voiding the signature.
    """
    monkeypatch.setattr(storage_module.settings, "s3_signing_domain", "s3.example.test")
    client = boto3.client("s3")
    client.create_bucket(Bucket="private-bucket")
    client.put_object(Bucket="private-bucket", Key="expense-1.pdf", Body=b"receipt")

    # The endpoint the API uploads through, as deployment sets it: a container
    # name on the pod network, which is exactly what must not end up in a URL.
    class _Private(storage_module._PrivateS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"
        AWS_S3_ENDPOINT_URL = "garage:3900"
        AWS_S3_USE_SSL = False

    url = SyncStorage(_Private(), local_url_prefix=None).url("expense-1.pdf")

    assert url.startswith("https://s3.example.test/private-bucket/expense-1.pdf")
    assert "X-Amz-Signature" in url
    assert "garage:3900" not in url


@mock_aws
def test_private_s3_falls_back_to_the_endpoint_without_a_signing_domain(monkeypatch):
    """Dev and test have no public S3 host, and need none."""
    monkeypatch.setattr(storage_module.settings, "s3_signing_domain", "")
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    class _Private(storage_module._PrivateS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"

    store = SyncStorage(_Private(), local_url_prefix=None)
    store.save(b"receipt", "expense-2.pdf")

    url = store.url("expense-2.pdf")

    assert "expense-2.pdf" in url
    assert "X-Amz-Signature" in url


WINDOW = storage_module.SIGNED_URL_WINDOW
# A boundary, and two instants on either side of the next one.
AT_BOUNDARY = 1_800_000_000 // WINDOW * WINDOW
LATE_IN_WINDOW = AT_BOUNDARY + WINDOW - 1
NEXT_WINDOW = AT_BOUNDARY + WINDOW


def _signed_at(monkeypatch, when: float) -> str:
    """A signed URL for one file, as of `when`."""
    monkeypatch.setattr(storage_module.time, "time", lambda: when)

    class _Private(storage_module._PrivateS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"

    return str(SyncStorage(_Private(), local_url_prefix=None).url("piece-1.pdf"))


def test_window_start_is_the_boundary_below():
    """A signing window starts at the last boundary at or before the given time."""
    assert storage_module.window_start(AT_BOUNDARY) == AT_BOUNDARY
    assert storage_module.window_start(LATE_IN_WINDOW) == AT_BOUNDARY
    assert storage_module.window_start(NEXT_WINDOW) == NEXT_WINDOW


@mock_aws
def test_two_signings_in_one_window_give_the_very_same_url(monkeypatch):
    """Byte for byte, or none of the caching this buys ever happens.

    A signature covers the instant it was made, so the obvious implementation
    hands out a different URL every second: never a cache hit, and every layer
    that recognises a file by its URL stops recognising it.
    """
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    first = _signed_at(monkeypatch, AT_BOUNDARY + 1)
    second = _signed_at(monkeypatch, LATE_IN_WINDOW)

    assert first == second


@mock_aws
def test_the_url_changes_once_the_window_turns_over(monkeypatch):
    """The other half: a URL that never changed would never expire either."""
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    assert _signed_at(monkeypatch, LATE_IN_WINDOW) != _signed_at(
        monkeypatch, NEXT_WINDOW
    )


@mock_aws
def test_a_url_signed_at_the_end_of_a_window_still_lasts_a_whole_one(monkeypatch):
    """The reason the signature covers two windows rather than one.

    Rounding the expiry alone leaves whoever asks a second before the boundary
    with a URL good for a second — which is the musician opening a part as the
    clock turns over, on the venue's network, with no way to ask for another.
    """
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    url = _signed_at(monkeypatch, LATE_IN_WINDOW)

    query = parse_qs(urlparse(url).query)
    signed_at = datetime.strptime(query["X-Amz-Date"][0], "%Y%m%dT%H%M%SZ").replace(
        tzinfo=UTC
    )
    expires_at = signed_at.timestamp() + int(query["X-Amz-Expires"][0])
    assert expires_at - LATE_IN_WINDOW >= WINDOW


@mock_aws
def test_an_ordinary_read_keeps_the_ordinary_signer():
    """The windowed signer is registered on the client that also reads objects.

    It answers `choose-signer` for every GetObject, presigned or not, so without
    the guard on the signing type an ordinary read would be signed as a query
    URL — which is not a signature Garage accepts for a request that carries an
    Authorization header. Nothing about the URLs above would look wrong.
    """
    client = boto3.client("s3")
    client.create_bucket(Bucket="private-bucket")
    client.put_object(Bucket="private-bucket", Key="piece-1.pdf", Body=b"score")

    class _Private(storage_module._PrivateS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"

    with SyncStorage(_Private(), local_url_prefix=None).open("piece-1.pdf") as handle:
        assert handle.read() == b"score"


@mock_aws
def test_s3_size_of_a_missing_object_raises_file_not_found():
    """Callers guard on FileNotFoundError; S3 must speak the same language."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._SharedS3):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"

    store = SyncStorage(_Public(), local_url_prefix=None)

    with pytest.raises(FileNotFoundError):
        store.size("never-uploaded.pdf")


@mock_aws
def test_s3_size_propagates_anything_that_is_not_a_missing_object():
    """A broken bucket must not pass for an empty file."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._SharedS3):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"

    store = SyncStorage(_Public(), local_url_prefix=None)
    store.save(b"data", "logo-3.png")
    denied = ClientError(
        {"Error": {"Code": "403"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        "HeadObject",
    )

    with (
        mock.patch.object(store._backend._s3, "head_object", side_effect=denied),
        pytest.raises(ClientError),
    ):
        store.size("logo-3.png")


def test_url_helpers_none_when_unset():
    """A missing avatar or logo has no URL."""
    assert avatar_url(None) is None
    assert logo_url(None) is None


@mock_aws
def test_build_selects_s3_backend(monkeypatch):
    """With the S3 backend, both stores give absolute URLs."""
    monkeypatch.setattr(storage_module.settings, "storage_backend", "s3")

    public, private = storage_module._build()

    # S3-backed stores produce absolute URLs (no local /uploads prefix).
    assert public.sync._local_url_prefix is None
    assert private.sync._local_url_prefix is None


@mock_aws
def test_s3_open_reads_an_object_back():
    """The base backend leaves `open` unimplemented; production needs it."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._SharedS3):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"

    store = SyncStorage(_Public(), local_url_prefix=None)
    store.save(b"a score", "piece-1.pdf")

    with store.open("piece-1.pdf") as handle:
        assert handle.read() == b"a score"


@mock_aws
def test_s3_open_of_a_missing_object_raises_file_not_found():
    """Opening a file that is not in S3 raises FileNotFoundError."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._SharedS3):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"

    store = SyncStorage(_Public(), local_url_prefix=None)

    with pytest.raises(FileNotFoundError):
        store.open("never-uploaded.pdf")


@mock_aws
def test_s3_open_propagates_anything_that_is_not_a_missing_object():
    """A denied bucket must not pass for a file that was never uploaded."""
    boto3.client("s3").create_bucket(Bucket="public-bucket")

    class _Public(storage_module._SharedS3):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "public-bucket"

    store = SyncStorage(_Public(), local_url_prefix=None)
    store.save(b"a score", "piece-2.pdf")
    denied = ClientError(
        {"Error": {"Code": "403"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        "GetObject",
    )

    with (
        mock.patch.object(store._backend._s3, "get_object", side_effect=denied),
        pytest.raises(ClientError),
    ):
        store.open("piece-2.pdf")


@mock_aws
def test_a_read_does_not_ask_the_server_to_be_checksummed():
    """The SDK must not compare a number the two sides derive differently.

    `upload_fileobj` goes multipart above 8 MiB, and a multipart object's stored
    checksum hashes its parts' hashes rather than its bytes. Real S3 marks that
    with a part-count suffix, which botocore reads as "do not compare"; Garage
    returns the value bare, so every read of a file over the threshold raised
    `FlexibleChecksumError` — indistinguishable from corruption, and it took the
    thumbnail worker down twenty times per oversized PDF.

    Asserted on the request the SDK builds rather than on a large object, since
    what decides this is whether `ChecksumMode` is asked for at all.
    """
    boto3.client("s3").create_bucket(Bucket="private-bucket")

    class _Private(storage_module._PrivateS3Storage):
        AWS_ACCESS_KEY_ID = "test"
        AWS_SECRET_ACCESS_KEY = "test"
        AWS_S3_BUCKET_NAME = "private-bucket"

    store = _Private()
    store.write(io.BytesIO(b"score"), "piece-1.pdf")

    asked: list[dict] = []
    store._s3.meta.events.register(
        "before-call.s3.GetObject", lambda params, **_: asked.append(params)
    )
    with SyncStorage(store, local_url_prefix=None).open("piece-1.pdf") as handle:
        assert handle.read() == b"score"

    assert asked, "the read did not reach GetObject"
    assert "x-amz-checksum-mode" not in {k.lower() for k in asked[0]["headers"]}


@pytest.mark.parametrize(
    "error",
    [
        ClientError({"Error": {"Code": "AccessDenied"}}, "DeleteObject"),
        PermissionError("read-only"),
    ],
)
def test_a_failed_delete_is_logged_and_not_raised(error, caplog):
    """A failed delete is reported as an error, and the request goes on."""
    backend = mock.Mock(spec=FileSystemStorage)
    backend.delete.side_effect = error

    SyncStorage(backend, local_url_prefix=None).delete("a.png")

    [record] = caplog.records
    assert record.levelname == "ERROR"
    assert record.getMessage() == "Could not delete the stored file a.png"
