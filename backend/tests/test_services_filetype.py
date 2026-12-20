import pytest

from fanfaron.services import filetype
from tests import files


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (files.PNG, "image/png"),
        (files.JPEG, "image/jpeg"),
        (files.WEBP, "image/webp"),
        (files.GIF, "image/gif"),
        (files.PDF, "application/pdf"),
        (files.MP3, "audio/mpeg"),
        (files.WAV, "audio/wav"),
        (files.OGG, "audio/ogg"),
        (files.M4A, "audio/mp4"),
        (files.AAC, "audio/aac"),
        (files.WEBM, "audio/webm"),
    ],
)
def test_sniff_identifies_every_accepted_format(sample, expected):
    """Real bytes of each type the app takes, produced by an encoder or a spec."""
    assert filetype.sniff(sample) == expected


@pytest.mark.parametrize("sample", [files.HTML, files.SVG, files.UNKNOWN])
def test_sniff_refuses_what_it_does_not_know(sample):
    """The two that matter are here: a page and a drawing that both run script."""
    assert filetype.sniff(sample) is None


def test_sniff_ignores_a_file_too_short_to_have_a_signature():
    """A file shorter than any signature has no known type."""
    assert filetype.sniff(b"tiny") is None


def test_sniff_tells_the_two_riff_forms_apart():
    """WebP and WAV open on the same four bytes and differ four bytes later."""
    assert filetype.sniff(files.WEBP) == "image/webp"
    assert filetype.sniff(files.WAV) == "audio/wav"
    assert filetype.sniff(b"RIFF____AVI " + b"\x00" * 16) is None


def test_sniff_tells_a_raw_aac_frame_from_an_mp3_one():
    """Both open on eleven set bits; only the layer field separates them.

    Tested because the order of the two checks is what makes it work: the AAC
    frame satisfies the MP3 test as well, so reversing them reads every AAC
    file as an MP3.
    """
    assert filetype.sniff(files.AAC) == "audio/aac"
    assert filetype.sniff(b"\xff\xfb\x90\x00" + b"\x00" * 16) == "audio/mpeg"
    assert filetype.sniff(b"\xff\x01\x02\x03" + b"\x00" * 16) is None


def test_sniff_reads_an_mp4_brand_and_not_just_the_box():
    """`ftyp` alone says MP4-family; the brand says which member."""
    assert filetype.sniff(files.M4A) == "audio/mp4"
    unknown_brand = (32).to_bytes(4, "big") + b"ftypqqqq" + b"\x00" * 20
    assert filetype.sniff(unknown_brand) is None


def test_extension_for_covers_every_type_it_can_return():
    """No accepted type may fall through to the neutral name."""
    for content_type in filetype.EXTENSION_BY_TYPE:
        assert filetype.extension_for(content_type) != filetype.FALLBACK_EXTENSION


def test_extension_for_names_the_unrecognised_neutrally():
    """An unknown or refused type gets the neutral .bin extension."""
    assert filetype.extension_for("text/html") == ".bin"
    assert filetype.extension_for(filetype.FALLBACK_TYPE) == ".bin"


def test_no_extension_can_be_served_as_a_document():
    """The property the whole module exists for.

    An extension decides the Content-Type the storage backend stamps on an
    object, and that type decides whether a browser renders or downloads it.
    None of ours may map to something it renders.
    """
    import mimetypes

    from fanfaron.services import storage  # noqa: F401  (registers the mappings)

    renders_as_a_document = {
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "text/xml",
        "application/xml",
        "text/javascript",
    }
    named = [*filetype.EXTENSION_BY_TYPE.values(), filetype.FALLBACK_EXTENSION]
    for extension in named:
        guessed, _ = mimetypes.guess_type(f"upload{extension}")
        assert guessed not in renders_as_a_document


def test_safe_original_name_replaces_a_direction_override():
    """A name holding U+202E renders its tail reversed, so this one reads as
    `photo.exe` in the attachment list while really ending in `gnp.exe`."""
    assert filetype.safe_original_name("photo‮gnp.exe") == "photo_gnp.exe"


def test_safe_original_name_replaces_invisible_controls():
    """A NUL or a bidi isolate is not visible, so it cannot be judged."""
    assert filetype.safe_original_name("ok\x00.pdf") == "ok_.pdf"
    assert filetype.safe_original_name("in⁦voice.pdf") == "in_voice.pdf"


def test_safe_original_name_caps_the_length():
    """Nothing else capped this: 4 kB names were accepted, ten per request, and
    only Starlette's multipart header buffer refused anything larger."""
    capped = filetype.safe_original_name("a" * 4000 + ".png")

    assert len(capped) == filetype.MAX_ORIGINAL_NAME


def test_safe_original_name_trims_but_keeps_a_plain_name():
    """Negative control: what a real upload is called comes back untouched."""
    assert filetype.safe_original_name("  Trombone 2.pdf  ") == "Trombone 2.pdf"


def test_safe_original_name_yields_nothing_it_cannot_show():
    """Empty rather than a default, which each caller owns."""
    assert filetype.safe_original_name(None) == ""
    assert filetype.safe_original_name("   ") == ""


def test_safe_original_name_leaves_a_lying_extension_alone():
    """Stated as a limit, not an oversight: reconciling an extension needs the
    type the bytes end up stored under, and four of the five callers re-encode
    them after this runs. `invoice.pdf.html` therefore survives — visibly."""
    assert filetype.safe_original_name("invoice.pdf.html") == "invoice.pdf.html"
