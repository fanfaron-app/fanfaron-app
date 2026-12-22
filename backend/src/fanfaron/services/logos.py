"""A band's logo: checked, downscaled and stored in one place.

Shared by band creation, which takes the logo in the same request, and by the
settings route that replaces it later. Link cards show a picture made from it,
the first time a card asks for it.
"""

import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlparse

from fastapi import UploadFile, status
from PIL import Image

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Fanfare
from fanfaron.services import filetype, images
from fanfaron.services.storage import public_files

logger = logging.getLogger(__name__)

ALLOWED_LOGO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_LOGO_SIZE = 2 * 1024 * 1024  # 2 MB


@dataclass(frozen=True)
class CheckedLogo:
    """A logo that passed every check, downscaled and ready to store."""

    content: bytes
    extension: str


async def check_logo(file: UploadFile) -> CheckedLogo:
    """Refuse a file that cannot be a logo, and downscale the one that can.

    Nothing is written here, so a caller can check before it changes anything.
    """
    content = await file.read()
    if len(content) > MAX_LOGO_SIZE:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            ErrorCode.IMAGE_TOO_LARGE,
            "File must be under 2 MB",
            params={"max_mb": MAX_LOGO_SIZE // (1024 * 1024)},
        )

    content_type = filetype.sniff(content)
    if content_type not in ALLOWED_LOGO_TYPES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            ErrorCode.IMAGE_TYPE_NOT_ALLOWED,
            "File must be JPEG, PNG, or WebP",
        )

    content, content_type = await images.downscale(
        content, content_type, images.LOGO_MAX_EDGE
    )
    return CheckedLogo(content, filetype.extension_for(content_type))


async def store_logo(fanfare: Fanfare, logo: CheckedLogo) -> str | None:
    """Store a checked logo and point the band at it.

    Returns the key of the logo it replaces. The caller deletes that file once
    its commit succeeds: deleting it here would leave the band pointing at a
    missing file if the commit then failed.
    """
    previous = fanfare.logo
    filename = f"logo-{fanfare.id}-{secrets.token_hex(4)}{logo.extension}"
    fanfare.logo = await public_files.save(logo.content, filename)
    return previous


def card_image_name(logo: str) -> str:
    """The key of the picture that link cards show, made from a logo."""
    stem = logo.rsplit(".", 1)[0]
    return f"{stem}-card.jpg"


def old_card_logo_name(logo: str) -> str:
    """The key of the small square copy of a logo that link cards showed
    until 2026-11. Some are still stored, and go with their logo."""
    stem = logo.rsplit(".", 1)[0]
    return f"{stem}-card.png"


async def card_image(fanfare: Fanfare) -> str | None:
    """The address of the picture of a band's link cards, made the first time
    a card asks for it. None when the band has no logo, or when it cannot be
    read."""
    if not fanfare.logo:
        return None

    name = card_image_name(fanfare.logo)
    try:
        await public_files.size(name)
        return public_files.url(name)
    except FileNotFoundError:
        pass

    try:
        content = await public_files.read(fanfare.logo)
        picture = await images.link_card(content, urlparse(settings.app_url).netloc)
    except OSError, ApiError, Image.DecompressionBombError:
        logger.warning("No card picture of the logo %s", fanfare.logo, exc_info=True)
        return None

    await public_files.save(picture, name)
    return public_files.url(name)


async def delete_logo_files(logo: str | None) -> None:
    """Delete a logo and the pictures made from it for link cards."""
    if not logo:
        return

    await public_files.delete(logo)
    await public_files.delete(card_image_name(logo))
    await public_files.delete(old_card_logo_name(logo))
