"""Downscale uploaded images before they are stored.

The cap differs by what the image is for, because so does the size it is ever
shown at. An avatar never exceeds a thumbnail; a logo tops out at a band
header; a photo attached to an announcement is looked at full-screen on a
phone; a receipt is not looked at at all but *read*, for an amount or a VAT
rate, which is why it keeps the most pixels and the least compression.

Everything is re-encoded to WebP, already among the accepted upload types and
markedly smaller than PNG or JPEG at equal quality. What is not a still image
— PDFs, audio, animated GIFs — passes through untouched, and so does a WebP
that already fits its cap, since clients shrink images before uploading them.
Passing through untouched is not the same as going unread: anything that is an
image has the size in its header checked first, because bytes stored as they
arrived are the bytes every client is later handed.
"""

import asyncio
import io
from concurrent.futures import ThreadPoolExecutor

from fastapi import status
from PIL import (
    Image,
    ImageDraw,
    ImageFilter,
    ImageFont,
    ImageOps,
    ImageStat,
    UnidentifiedImageError,
)

from fanfaron.errors import ApiError, ErrorCode

# Source pixels a still image may hold. Its byte size bounds nothing: 722 kB of
# flat-colour PNG holds 179 megapixels, and decoding that costs 929 MB and six
# seconds. Pixels are the only thing worth counting, and the count is in the
# header, so it is read before a single row is decoded. Eight thousand by six
# leaves every camera and every 600 dpi scan of a page under the bar, and the
# cost of the largest thing that passes is measured rather than assumed: 2.3 s
# and 217 MB, against 5.8 s and 929 MB for what used to pass.
MAX_SOURCE_PIXELS = 50_000_000

# JPEG would have been safe without any of this: `thumbnail` drafts it through
# libjpeg's DCT scaling, so a hundred megapixels never materialise. PNG and
# WebP have no draft, which is why the bound is on the format-agnostic count.
#
# Pillow keeps its own limit, but only *raises* past twice its value — between
# the two it emits a warning, which interrupts nothing and was the whole of the
# guard here. Pointing it at ours leaves no band where only one of them speaks.
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS

# One image at a time per process. Decoding is processor work with a peak in
# the hundreds of megabytes, so this pool exists to keep it off the event loop
# — where a single legitimate upload held a Granian worker for a second and a
# half — and not to run more of it at once than one request already did.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="image")

# Longest edge kept, per use. Derived from the largest CSS size each is shown
# at, times three for dense screens.
AVATAR_MAX_EDGE = 512
LOGO_MAX_EDGE = 1024
ATTACHMENT_MAX_EDGE = 2048
RECEIPT_MAX_EDGE = 3000

# Receipts are read, not viewed: their small print survives poorly at the
# quality that is plenty for a photograph.
DEFAULT_QUALITY = 82
RECEIPT_QUALITY = 92

WEBP_TYPE = "image/webp"

# EXIF tag holding display orientation.
EXIF_ORIENTATION = 274

# Animated GIFs are excluded on purpose: re-encoding one to a still WebP would
# silently drop the animation.
RESIZABLE_TYPES = {"image/jpeg", "image/png", "image/webp"}

# Images whose header is read, which is wider than the set that gets re-encoded.
# A GIF reaches the bucket byte for byte, so the count below is the only thing
# between an upload and every client that opens the page it hangs on: forty-three
# bytes announce twenty thousand pixels square, and the tab asked to render them
# asks the system for two gigabytes.
MEASURED_TYPES = RESIZABLE_TYPES | {"image/gif"}


def _too_many_pixels() -> ApiError:
    """The refusal, built in one place so both paths to it read the same."""
    max_mp = MAX_SOURCE_PIXELS // 1_000_000
    return ApiError(
        status.HTTP_400_BAD_REQUEST,
        ErrorCode.IMAGE_TOO_MANY_PIXELS,
        f"Image exceeds {max_mp} megapixels",
        params={"max_mp": max_mp},
    )


async def downscale(
    content: bytes,
    content_type: str,
    max_edge: int,
    quality: int = DEFAULT_QUALITY,
) -> tuple[bytes, str]:
    """Shrink an image off the event loop and return ``(bytes, content_type)``.

    The work itself is [`_downscale`][fanfaron.services.images._downscale]; this
    is the only way in, so that no call site can put a decode back on the loop
    by forgetting to.
    """
    return await asyncio.get_running_loop().run_in_executor(
        _pool, _downscale, content, content_type, max_edge, quality
    )


def _downscale(
    content: bytes,
    content_type: str,
    max_edge: int,
    quality: int,
) -> tuple[bytes, str]:
    """Shrink an image and return ``(bytes, content_type)``.

    ``content_type`` is what the bytes were identified as, never what the client
    called them, so this decides on facts. Anything that is not a resizable
    still image, and anything Pillow cannot read, is returned unchanged under
    the type it came in with: the byte-size cap the routers enforce already
    bounds what an unreadable upload can cost, and the name it will be stored
    under is derived from the type rather than from this call.

    An image too large to decode is the one thing refused outright, because
    passing it through would store the bomb and serve it to every client that
    opens the page it was attached to. That refusal covers the formats kept as
    they came too, not only the ones re-encoded: a GIF is read for its size and
    then handed back whole.
    """
    if content_type not in MEASURED_TYPES:
        return content, content_type

    try:
        with Image.open(io.BytesIO(content)) as opened:
            width, height = opened.size
            if width * height > MAX_SOURCE_PIXELS:
                raise _too_many_pixels()

            # Measured, then left alone: re-encoding an animated GIF to a still
            # WebP would drop the animation. Pillow reports the larger of the
            # logical screen and the first frame, so neither of the two sizes a
            # GIF can announce slips past the count above.
            if content_type not in RESIZABLE_TYPES:
                return content, content_type

            # Clients shrink images before sending them, so a WebP that already
            # fits the cap has been through an encoder once and a second pass
            # would cost quality for nothing. Only a file with no orientation
            # left to apply can be passed through: the shortcut returns the
            # original bytes, which is exactly what exif_transpose would fix.
            if (
                content_type == WEBP_TYPE
                and max(opened.size) <= max_edge
                and opened.getexif().get(EXIF_ORIENTATION, 1) == 1
            ):
                return content, content_type

            # Phones record orientation in EXIF rather than rotating pixels;
            # dropping the tag without applying it turns portraits sideways.
            image = ImageOps.exif_transpose(opened) or opened
            if image.mode not in ("RGB", "RGBA", "L"):
                image = image.convert("RGBA" if "A" in image.mode else "RGB")

            # thumbnail only ever shrinks, so a small upload is left at its size.
            image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="WEBP", quality=quality, method=6)
    except Image.DecompressionBombError:
        # Pillow's limit, set to ours above, fires from inside `open` at twice
        # the ceiling — before the explicit count has anything to look at. Same
        # answer either way, so a caller cannot tell which one spoke.
        raise _too_many_pixels() from None
    except UnidentifiedImageError, OSError, ValueError:
        return content, content_type

    return buffer.getvalue(), WEBP_TYPE


# The picture of a link card: 1200 by 630, the size the link previews of chats
# and social sites are made for. The logo is centred and fits in a square much
# smaller than the height, so a chat that crops the picture to a square in its
# middle keeps the whole logo.
LINK_CARD_SIZE = (1200, 630)
LINK_CARD_LOGO_BOX = 430
LINK_CARD_NIGHT = (0x1C, 0x25, 0x41)  # The night blue of the app.
LINK_CARD_BRASS = (0xF2, 0xB2, 0x33)  # The brass of the app.
LINK_CARD_IVORY = (0xFA, 0xF7, 0xF0)
LINK_CARD_RADIUS = 36
LINK_CARD_QUALITY = 85
# A small logo is enlarged at most this much: past it, it gets blurry.
LINK_CARD_MAX_ENLARGEMENT = 2
# Under this contrast with the night blue, a logo on a transparent background
# goes on ivory instead: a dark logo would disappear.
LINK_CARD_MIN_CONTRAST = 3


async def link_card(content: bytes, address: str) -> bytes:
    """The picture of a band's link card, as a JPEG, made off the event loop.
    `address` is the app's, written in a corner."""
    return await asyncio.get_running_loop().run_in_executor(
        _pool, _link_card, content, address
    )


def _link_card(content: bytes, address: str) -> bytes:
    """A logo centred on the night blue of the app, with the app's address in
    a corner. A logo with its own background, which covers its whole box, is
    drawn as a card with rounded corners and a shadow: put flat on the night
    blue, it looked like a sticker. A dark logo on a transparent background
    goes on ivory."""
    with Image.open(io.BytesIO(content)) as opened:
        width, height = opened.size
        if width * height > MAX_SOURCE_PIXELS:
            raise _too_many_pixels()

        scale = min(LINK_CARD_LOGO_BOX / max(width, height), LINK_CARD_MAX_ENLARGEMENT)
        logo = opened.convert("RGBA").resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            Image.Resampling.LANCZOS,
        )

    opaque = logo.getchannel("A").getextrema()[0] == 255
    background, wordmark = LINK_CARD_NIGHT, LINK_CARD_BRASS
    if not opaque and _contrast(_mean_colour(logo), LINK_CARD_NIGHT) < (
        LINK_CARD_MIN_CONTRAST
    ):
        background, wordmark = LINK_CARD_IVORY, LINK_CARD_NIGHT

    card = Image.new("RGBA", LINK_CARD_SIZE, (*background, 255))
    x = (card.width - logo.width) // 2
    y = (card.height - logo.height) // 2
    if opaque:
        logo = _rounded(logo)
        card.alpha_composite(_shadow(card.size, logo, (x, y)))

    card.alpha_composite(logo, (x, y))
    draw = ImageDraw.Draw(card)
    font = ImageFont.load_default(26)
    draw.text(
        (card.width - 44 - draw.textlength(address, font=font), card.height - 58),
        address,
        font=font,
        fill=wordmark,
    )
    output = io.BytesIO()
    card.convert("RGB").save(
        output, "JPEG", quality=LINK_CARD_QUALITY, optimize=True, progressive=True
    )
    return output.getvalue()


def _mean_colour(logo: Image.Image) -> tuple[float, float, float]:
    """The mean colour of what shows of a logo: its pixels that are not
    transparent."""
    mask = logo.getchannel("A").point(lambda alpha: 255 if alpha > 127 else 0)
    if mask.getbbox() is None:
        return LINK_CARD_BRASS

    red, green, blue = ImageStat.Stat(logo.convert("RGB"), mask).mean
    return red, green, blue


def _contrast(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    """The WCAG contrast ratio of two sRGB colours."""
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _luminance(colour: tuple[float, ...]) -> float:
    """The WCAG relative luminance of an sRGB colour."""
    channels = [
        value / 255 / 12.92
        if value / 255 <= 0.04045
        else ((value / 255 + 0.055) / 1.055) ** 2.4
        for value in colour[:3]
    ]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _rounded(logo: Image.Image) -> Image.Image:
    """The logo with rounded corners."""
    mask = Image.new("L", logo.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, logo.width - 1, logo.height - 1), LINK_CARD_RADIUS, fill=255
    )
    rounded = logo.copy()
    rounded.putalpha(mask)
    return rounded


def _shadow(
    size: tuple[int, int], logo: Image.Image, at: tuple[int, int]
) -> Image.Image:
    """A soft shadow under a logo drawn as a card, a little below it."""
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    x, y = at
    ImageDraw.Draw(shadow).rounded_rectangle(
        (x, y + 8, x + logo.width, y + 8 + logo.height),
        LINK_CARD_RADIUS,
        fill=(0, 0, 0, 110),
    )
    return shadow.filter(ImageFilter.GaussianBlur(18))
