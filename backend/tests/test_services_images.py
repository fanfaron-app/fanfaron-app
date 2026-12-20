import io

import pytest
from fastapi import HTTPException
from PIL import Image

from fanfaron.services import images
from tests import files


def _png(width: int, height: int, mode: str = "RGB") -> bytes:
    """Encode a solid image of the given size."""
    buffer = io.BytesIO()
    Image.new(mode, (width, height), (200, 30, 30) if mode == "RGB" else 128).save(
        buffer, format="PNG"
    )
    return buffer.getvalue()


def _size(content: bytes) -> tuple[int, int]:
    """Read back the dimensions of an encoded image."""
    with Image.open(io.BytesIO(content)) as image:
        return image.size


@pytest.mark.parametrize(
    ("max_edge", "expected"),
    [
        (images.AVATAR_MAX_EDGE, (512, 384)),
        (images.LOGO_MAX_EDGE, (1024, 768)),
        (images.ATTACHMENT_MAX_EDGE, (2048, 1536)),
        (images.RECEIPT_MAX_EDGE, (3000, 2250)),
    ],
)
async def test_downscale_caps_the_longest_edge_and_keeps_the_ratio(max_edge, expected):
    """A large image shrinks to its edge limit, keeps its ratio and becomes WebP."""
    content, content_type = await images.downscale(
        _png(4000, 3000), "image/png", max_edge
    )

    assert _size(content) == expected
    assert content_type == images.WEBP_TYPE


async def test_downscale_shrinks_a_real_sized_logo():
    """The point of the exercise: a multi-megabyte upload must stop being one."""
    original = _png(3000, 3000)

    content, _ = await images.downscale(original, "image/png", images.LOGO_MAX_EDGE)

    assert len(content) < len(original) / 4


def _webp(width: int, height: int, quality: int = 92) -> bytes:
    """Encode a solid WebP, standing in for a client-shrunk upload."""
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(
        buffer, format="WEBP", quality=quality
    )
    return buffer.getvalue()


async def test_downscale_passes_through_a_webp_already_within_the_cap():
    """Clients shrink before sending: re-encoding costs quality for nothing."""
    original = _webp(1024, 768)

    content, content_type = await images.downscale(
        original, images.WEBP_TYPE, images.ATTACHMENT_MAX_EDGE
    )

    assert content == original
    assert content_type == images.WEBP_TYPE


async def test_downscale_still_shrinks_an_oversized_webp():
    """A WebP larger than the limit is still shrunk."""
    content, content_type = await images.downscale(
        _webp(4000, 3000), images.WEBP_TYPE, images.ATTACHMENT_MAX_EDGE
    )

    assert _size(content) == (2048, 1536)
    assert content_type == images.WEBP_TYPE


async def test_downscale_re_encodes_a_small_webp_that_still_carries_orientation():
    """The shortcut returns the original bytes, which would keep a portrait
    lying on its side."""
    buffer = io.BytesIO()
    image = Image.new("RGB", (400, 200), (10, 20, 30))
    exif = image.getexif()
    exif[images.EXIF_ORIENTATION] = 6
    image.save(buffer, format="WEBP", exif=exif)

    content, _ = await images.downscale(
        buffer.getvalue(), images.WEBP_TYPE, images.ATTACHMENT_MAX_EDGE
    )

    assert _size(content) == (200, 400)


async def test_downscale_never_enlarges():
    """An image smaller than the limit keeps its size."""
    content, _ = await images.downscale(_png(64, 48), "image/png", images.LOGO_MAX_EDGE)

    assert _size(content) == (64, 48)


async def test_downscale_applies_exif_orientation():
    """Phones tag rotation instead of rotating pixels; dropping it turns
    portraits sideways."""
    buffer = io.BytesIO()
    image = Image.new("RGB", (400, 200), (10, 20, 30))
    exif = image.getexif()
    exif[274] = 6  # rotate 90° clockwise on display
    image.save(buffer, format="JPEG", exif=exif)

    content, _ = await images.downscale(buffer.getvalue(), "image/jpeg", 4000)

    assert _size(content) == (200, 400)


async def test_downscale_converts_an_unsupported_mode():
    """A palette image is converted to WebP at the same size."""
    content, content_type = await images.downscale(
        _png(800, 600, mode="P"), "image/png", images.LOGO_MAX_EDGE
    )

    assert content_type == images.WEBP_TYPE
    assert _size(content) == (800, 600)


@pytest.mark.parametrize(
    "content_type",
    ["application/pdf", "audio/mpeg", "application/octet-stream"],
)
async def test_downscale_leaves_everything_else_alone(content_type):
    """What is not an image is not opened at all. GIFs are, so they are tested
    below on a real one: listed here, this would pass because Pillow cannot read
    the payload, which is not the reason a GIF is kept."""
    original = b"not an image at all"

    content, kept_type = await images.downscale(original, content_type, 1024)

    assert content == original
    assert kept_type == content_type


async def test_downscale_keeps_a_gif_whole_once_it_has_been_measured():
    """The animation survives — that is why a GIF is not re-encoded — but it is
    read on the way past. Negative control for the three tests after it."""
    content, content_type = await images.downscale(files.GIF, "image/gif", 1024)

    assert content == files.GIF
    assert content_type == "image/gif"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_downscale_refuses_a_gif_past_the_pixel_ceiling():
    """A GIF is stored byte for byte, so nothing downstream will shrink it: the
    cap is all there is between forty-three bytes and the two gigabytes the tab
    rendering them asks the system for."""
    with pytest.raises(HTTPException) as raised:
        await images.downscale(files.gif_claiming(8000, 7000), "image/gif", 2048)

    assert raised.value.status_code == 400
    assert "50 megapixels" in raised.value.detail


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_downscale_refuses_a_gif_that_hides_its_size_in_its_frame():
    """The evasion the cap has to survive: a GIF states its size twice, and one
    declaring a single pixel of screen still gets its frame allocated."""
    with pytest.raises(HTTPException) as raised:
        await images.downscale(
            files.gif_claiming(8000, 7000, in_frame=True), "image/gif", 2048
        )

    assert raised.value.status_code == 400


async def test_downscale_refuses_a_gif_pillow_stops_at_the_door():
    """Past twice the ceiling `open` raises before the explicit count runs."""
    with pytest.raises(HTTPException) as raised:
        await images.downscale(files.gif_claiming(20000, 20000), "image/gif", 2048)

    assert raised.value.status_code == 400


async def test_downscale_returns_undecodable_content_untouched():
    """Failure is never fatal — the byte cap already bounds a bad upload."""
    original = b"\x89PNG\r\n\x1a\n truncated"

    content, content_type = await images.downscale(original, "image/png", 1024)

    assert content == original
    assert content_type == "image/png"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_downscale_refuses_an_image_past_the_pixel_ceiling():
    """56 megapixels: the band where Pillow's own limit merely warns, and where
    a 722 kB PNG used to cost 929 MB and six seconds of a Granian worker."""
    with pytest.raises(HTTPException) as raised:
        await images.downscale(files.png_claiming(8000, 7000), "image/png", 2048)

    assert raised.value.status_code == 400
    assert "50 megapixels" in raised.value.detail


async def test_downscale_refuses_an_image_pillow_stops_at_the_door():
    """Past twice the ceiling the refusal is raised from inside `open`, before
    the explicit count has a size to look at. Both must read the same."""
    with pytest.raises(HTTPException) as raised:
        await images.downscale(files.png_claiming(20000, 20000), "image/png", 2048)

    assert raised.value.status_code == 400
    assert "50 megapixels" in raised.value.detail


async def test_downscale_lets_through_an_image_just_under_the_ceiling():
    """Negative control: 49 megapixels is refused by nothing, and the header
    trick alone must not be what the two tests above are detecting."""
    original = files.png_claiming(7000, 7000)

    content, content_type = await images.downscale(original, "image/png", 2048)

    assert content == original
    assert content_type == "image/png"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_link_card_refuses_an_image_past_the_pixel_ceiling():
    """A stored logo is read the same way as an upload: a huge one is refused
    before it is decoded."""
    with pytest.raises(HTTPException) as raised:
        await images.link_card(files.png_claiming(8000, 7000), "fanfaron.app")

    assert raised.value.status_code == 400
