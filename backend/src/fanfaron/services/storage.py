"""File storage abstraction.

Two logical stores are exposed: ``public_files`` (avatars, logos, sheet music,
announcement and event attachments) and ``private_files`` (sensitive expense
receipts, served through short-lived presigned URLs). In dev/test both are
backed by the local filesystem and served under ``/uploads``; in production
they map to public and private S3 buckets on Garage.
"""

import asyncio
import io
import logging
import mimetypes
import time
from datetime import UTC, datetime
from typing import Any, BinaryIO

import boto3
from botocore.auth import AUTH_TYPE_MAPS, SIGV4_TIMESTAMP, S3SigV4QueryAuth
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi_storages import FileSystemStorage
from fastapi_storages.base import BaseStorage
from fastapi_storages.s3 import S3Storage

from fanfaron.config import PRIVATE_UPLOADS_DIR, UPLOADS_DIR, settings
from fanfaron.services.filetype import EXTENSION_BY_TYPE

logger = logging.getLogger(__name__)

# The backend stamps an object's Content-Type from the extension it is stored
# under, via `mimetypes` — which is how a spoofed `.html` used to end up served
# as a document. Names are derived from the bytes now, but the mapping back has
# to agree with the one that named them, and Python's table answers `audio/x-aac`
# and `audio/x-wav` where the app says `audio/aac` and `audio/wav`. Registering
# our own keeps the object and the database row telling the same story.
for _type, _extension in EXTENSION_BY_TYPE.items():
    mimetypes.add_type(_type, _extension)


class _SharedS3(S3Storage):  # type: ignore[misc]  # untyped third-party base
    """Common Garage/S3 credentials and endpoint for both buckets."""

    AWS_ACCESS_KEY_ID = settings.s3_access_key
    AWS_SECRET_ACCESS_KEY = settings.s3_secret_key
    AWS_S3_ENDPOINT_URL = settings.s3_endpoint_url
    AWS_S3_USE_SSL = settings.s3_use_ssl
    AWS_S3_SIGNATURE_VERSION = "s3v4"

    def __init__(self) -> None:
        super().__init__()
        # Stop the SDK checking a number the two sides do not compute the same
        # way. `upload_fileobj` switches to a multipart upload above 8 MiB, and
        # a multipart object's stored checksum is a hash of its parts' hashes,
        # not of its bytes. Real S3 says so by suffixing the value with the part
        # count, which botocore takes as its cue to skip the comparison; Garage
        # returns the value bare, so botocore compares it against the CRC32 of
        # the body and every read of a file over 8 MiB fails.
        #
        # It reads exactly like corruption and is not: nothing is wrong with the
        # object. What it cost until now is silent — `thumbnails.generate`
        # catches `FileNotFoundError, OSError` and this is neither, so a PDF over
        # the threshold took the worker down and was retried twenty times, and a
        # recording of a rehearsal is over it by a wide margin.
        #
        # What is given up is a corruption check on a hop that has none anyway:
        # the API reaches Garage in the clear over the container network, and the
        # ETag it already gets back is the same class of guarantee.
        self._s3.meta.config.response_checksum_validation = "when_required"

    def get_size(self, name: str) -> int:
        """Object size, reporting a missing object the way the filesystem does.

        Callers guard on ``FileNotFoundError`` because that is what the local
        backend raises; the S3 one raises ``ClientError`` whatever went wrong,
        so those guards were dead in production and one absent object took a
        whole listing down with it. Only a 404 is translated — anything else
        (denied, unreachable, misconfigured) must stay loud rather than pass
        for an empty file.
        """
        try:
            return int(super().get_size(name))
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(name) from exc

            raise

    def open(self, name: str) -> BinaryIO:
        """Read an object back, which the base class leaves unimplemented.

        Without this, anything reading a stored file works against the local
        backend and raises ``NotImplementedError`` in production — the same trap
        as ``get_size`` above, and just as silent until it is deployed. A
        missing object is reported as ``FileNotFoundError`` for the same reason.

        The whole object is read into memory rather than streamed: the callers
        are thumbnail rendering and the like, which need every byte anyway, and
        an attachment is capped well below what a worker can hold.
        """
        try:
            response = self._s3.get_object(
                Bucket=self.AWS_S3_BUCKET_NAME, Key=self.get_name(name)
            )
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(name) from exc

            raise

        return io.BytesIO(response["Body"].read())


class _PublicS3Storage(_SharedS3):
    """Public bucket: stable URLs via a custom domain served by nginx."""

    AWS_S3_BUCKET_NAME = settings.s3_public_bucket
    AWS_S3_CUSTOM_DOMAIN = settings.s3_public_domain

    def get_path(self, name: str) -> str:
        """Browser-facing URL for an object, over https behind a media domain.

        The base class derives the scheme from ``AWS_S3_USE_SSL``, which one
        flag away also decides how boto3 reaches the bucket. Those are not the
        same question: the API talks to Garage in the clear over the container
        network, so the flag is false, and every media URL came out as http —
        which the browser then refused against a CSP naming https.
        """
        if not self.AWS_S3_CUSTOM_DOMAIN:
            return str(super().get_path(name))

        return f"https://{self.AWS_S3_CUSTOM_DOMAIN}/{name}"


# How long one signed URL is handed out for, and so how long a copy of a file
# outlives the access that produced it. Three hours because a musician plays a
# gig on whatever network the venue has: a URL that dies at 20:15 is a part that
# will not open, and refreshing it needs the very connection that is missing.
SIGNED_URL_WINDOW = 3 * 60 * 60

_WINDOWED_SIGNER = "fanfaron-windowed"


def window_start(now: float) -> int:
    """Start of the window `now` falls in."""
    return int(now // SIGNED_URL_WINDOW) * SIGNED_URL_WINDOW


class _WindowedS3QueryAuth(S3SigV4QueryAuth):  # type: ignore[misc]  # untyped base
    """Sign as of the current window's start rather than as of now.

    A signature covers the instant it was made, so two of them a second apart
    produce two different URLs for one file. That costs more than it looks: an
    URL nobody sees twice is never a cache hit, and every layer that decides
    what it already holds by comparing URLs — the browser's cache, the app's
    own — stops recognising a file it has.

    Freezing the clock to the window boundary makes the URL identical for
    everyone who asks inside that window, and signing for two windows means the
    one handed out last, a moment before the boundary, is still good for a whole
    window afterwards. So validity is between one window and two, never the "up
    to three hours, possibly ten seconds" that rounding the expiry alone gives.

    The freeze goes here rather than in ``add_auth`` because this is where the
    timestamp is read: the parent writes the real one, this replaces it, and
    everything downstream — ``X-Amz-Date``, the credential scope, the string to
    sign — reads what is in the request context.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._expires = 2 * SIGNED_URL_WINDOW

    def _modify_request_before_signing(self, request: Any) -> Any:
        started = datetime.fromtimestamp(window_start(time.time()), UTC)
        request.context["timestamp"] = started.strftime(SIGV4_TIMESTAMP)
        return super()._modify_request_before_signing(request)


AUTH_TYPE_MAPS[f"{_WINDOWED_SIGNER}-query"] = _WindowedS3QueryAuth


def _choose_windowed_signer(
    signature_version: str | None = None, **_: Any
) -> str | None:
    """Use the windowed signer for presigned URLs, and only for those.

    A client signs its own reads too, and those are ordinary requests that must
    keep the ordinary signer — hence the test on the suffix botocore appends for
    a presign. Returning None leaves the default in place.
    """
    if signature_version and signature_version.endswith("-query"):
        return _WINDOWED_SIGNER

    return None


class _PrivateS3Storage(_SharedS3):
    """Private bucket: signed URLs, windowed (no anonymous access)."""

    AWS_S3_BUCKET_NAME = settings.s3_private_bucket
    AWS_QUERYSTRING_AUTH = True

    def __init__(self) -> None:
        super().__init__()
        self._signer = self._build_signer()
        # Both clients, not just the signing one: without a signing domain the
        # fallback below presigns through `self._s3`, and a guarantee that holds
        # only under one configuration is not one.
        for client in (self._s3, self._signer):
            if client is not None:
                client.meta.events.register(
                    "choose-signer.s3.GetObject", _choose_windowed_signer
                )

    def _build_signer(self) -> Any:
        """A second client whose only job is to sign for the public host."""
        if not settings.s3_signing_domain:
            return None

        return boto3.client(
            "s3",
            endpoint_url=f"https://{settings.s3_signing_domain}",
            aws_access_key_id=self.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=self.AWS_SECRET_ACCESS_KEY,
            config=Config(signature_version=self.AWS_S3_SIGNATURE_VERSION),
        )

    def get_path(self, name: str) -> str:
        """Signed URL for a receipt, addressed to a host a browser can reach.

        The base class signs against the endpoint this process uploads through,
        which in production is the container name Garage answers on inside the
        pod: correct for writing, unreachable from a phone. A SigV4 signature
        covers the host it was made for, so swapping the host afterwards voids
        it — the public name has to be the one signed, which is what the second
        client is for.
        """
        if self._signer is None:
            return str(super().get_path(name))

        url: str = self._signer.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.AWS_S3_BUCKET_NAME, "Key": self.get_name(name)},
        )
        return url


class SyncStorage:
    """Blocking access to a store, over a fastapi-storages backend. For code
    that already runs off the event loop: a worker job declared sync, or a
    function run in a thread.

    Smooths over two backend quirks: ``save`` returns the stored key (not the
    absolute path that ``FileSystemStorage.write`` returns), and ``delete``
    tolerates a missing object (like ``Path.unlink(missing_ok=True)``).

    ``delete`` also logs a failure instead of raising. Files are deleted after
    the commit, so the change is already saved and the request must say so.
    """

    def __init__(self, backend: BaseStorage, *, local_url_prefix: str | None) -> None:
        self._backend = backend
        self._local_url_prefix = local_url_prefix

    def save(self, content: bytes, name: str) -> str:
        """Store ``content`` under ``name`` and return the stored key."""
        key: str = self._backend.get_name(name)
        self._backend.write(io.BytesIO(content), key)
        return key

    def save_file(self, handle: BinaryIO, name: str) -> str:
        """Store an open file under ``name`` and return the stored key. The
        file is sent in parts, never read whole into memory."""
        key: str = self._backend.get_name(name)
        self._backend.write(handle, key)
        return key

    def delete(self, name: str) -> None:
        """Delete an object, ignoring a missing file."""
        try:
            self._backend.delete(name)
        except FileNotFoundError:
            return
        except BotoCoreError, ClientError, OSError:
            # An error, so that it reaches Sentry: a file left behind may hold
            # personal data that was meant to go.
            logger.exception("Could not delete the stored file %s", name)

    def url(self, name: str) -> str:
        """Client-facing URL for a stored object."""
        if self._local_url_prefix is not None:
            return f"{self._local_url_prefix}/{name}"

        remote_url: str = self._backend.get_path(name)
        return remote_url

    def size(self, name: str) -> int:
        """Object size in bytes."""
        size: int = self._backend.get_size(name)
        return size

    def open(self, name: str) -> BinaryIO:
        """Open an object in binary mode."""
        handle: BinaryIO = self._backend.open(name)
        return handle

    def read(self, name: str) -> bytes:
        """The whole content of an object."""
        with self.open(name) as handle:
            return handle.read()


class Storage:
    """Access to a store from async code. Each transfer runs in a thread, so
    it never holds the event loop while a file goes to or comes from the
    bucket. ``sync`` is the blocking access, for code already off the loop."""

    def __init__(self, backend: BaseStorage, *, local_url_prefix: str | None) -> None:
        self.sync = SyncStorage(backend, local_url_prefix=local_url_prefix)

    async def save(self, content: bytes, name: str) -> str:
        """Store ``content`` under ``name`` and return the stored key."""
        return await asyncio.to_thread(self.sync.save, content, name)

    async def delete(self, name: str) -> None:
        """Delete an object, ignoring a missing file and logging a failure."""
        await asyncio.to_thread(self.sync.delete, name)

    def url(self, name: str) -> str:
        """Client-facing URL for a stored object. Signing it reaches no
        server, so it needs no thread."""
        return self.sync.url(name)

    async def size(self, name: str) -> int:
        """Object size in bytes."""
        return await asyncio.to_thread(self.sync.size, name)

    async def read(self, name: str) -> bytes:
        """The whole content of an object."""
        return await asyncio.to_thread(self.sync.read, name)


def _build() -> tuple[Storage, Storage]:
    """Build the (public, private) stores from settings."""
    if settings.storage_backend == "s3":
        return (
            Storage(_PublicS3Storage(), local_url_prefix=None),
            Storage(_PrivateS3Storage(), local_url_prefix=None),
        )

    # Dev/test: two filesystem backends under two directories, mirroring the two
    # buckets. Neither is access-controlled here — there is no signature to
    # check without Garage — so the split proves nothing about the guard. It
    # proves the routing: a file stored or served through the wrong facade lands
    # somewhere a test can point at. Sharing one directory made every such
    # mistake pass locally and appear only in production.
    return (
        Storage(FileSystemStorage(path=str(UPLOADS_DIR)), local_url_prefix="/uploads"),
        Storage(
            FileSystemStorage(path=str(PRIVATE_UPLOADS_DIR)),
            local_url_prefix="/private-uploads",
        ),
    )


public_files, private_files = _build()


def avatar_url(name: str | None) -> str | None:
    """Public URL for a user avatar, or None when unset."""
    return public_files.url(name) if name else None


def logo_url(name: str | None) -> str | None:
    """Public URL for a fanfare logo, or None when unset."""
    return public_files.url(name) if name else None


def absolute_url(url: str) -> str:
    """An address that can be fetched from anywhere.

    A path on this site gets the site's address. A path that looks like another
    host ("//elsewhere.org") stays a path here.
    """
    if url.startswith(("https://", "http://")):
        return url

    return f"{settings.app_url}/{url.lstrip('/')}"
