import io

import pytest
import zxingcpp
from PIL import Image

from hisba_ai.domain.errors import ImageRejectedError
from hisba_ai.domain.product import ProductRef
from hisba_ai.infrastructure.codes.link_resolver import HostLinkResolver
from hisba_ai.infrastructure.codes.zxing_reader import ZxingCodeReader
from hisba_ai.infrastructure.image.preprocessor import ImageSettings, PillowImagePreprocessor

RESOLVER = HostLinkResolver({"idea.uz": "idea", "www.alifshop.uz": "alifshop"})


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def qr_photo(text: str) -> bytes:
    """A QR code placed on a larger "label" background."""
    code = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=8)
    h, w = code.shape[:2]
    qr = Image.frombuffer("L", (w, h), bytes(memoryview(code)), "raw", "L", 0, 1)
    label = Image.new("RGB", (w * 3, h * 2), "white")
    label.paste(qr.convert("RGB"), (w, h // 2))
    return png(label)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://idea.uz/product/1?x=1#top", ProductRef("idea", "https://idea.uz/product/1?x=1")),
        ("http://WWW.IDEA.UZ/product/1", ProductRef("idea", "https://idea.uz/product/1")),
        ("m.idea.uz/p/2", ProductRef("idea", "https://m.idea.uz/p/2")),
        ("https://alifshop.uz/uz/moderated-offer/x", ProductRef("alifshop", None)),
    ],
)
def test_link_resolver_maps_hosts(text: str, expected: ProductRef) -> None:
    ref = RESOLVER.resolve(text)
    assert ref is not None
    assert ref.site_code == expected.site_code
    if expected.url is not None:
        assert ref.url == expected.url


@pytest.mark.parametrize(
    "text",
    [
        "https://notidea.uz/product/1",
        "https://ofd.soliq.uz/check?t=1",
        "ftp://idea.uz/x",
        "4607001234567",
        "",
    ],
)
def test_link_resolver_rejects_other_codes(text: str) -> None:
    assert RESOLVER.resolve(text) is None


def test_link_resolver_lists_site_codes() -> None:
    assert RESOLVER.site_codes == ["alifshop", "idea"]


async def test_zxing_reads_qr_from_photo() -> None:
    texts = await ZxingCodeReader().read(qr_photo("https://idea.uz/product/42"))
    assert texts == ["https://idea.uz/product/42"]


async def test_zxing_returns_nothing_for_garbage() -> None:
    assert await ZxingCodeReader().read(b"not an image") == []


async def test_preprocessor_downscales_to_jpeg() -> None:
    prep = PillowImagePreprocessor(ImageSettings(max_side=800))
    image = await prep.prepare(png(Image.new("RGB", (4000, 3000), "red")))

    assert image.media_type == "image/jpeg"
    assert (image.width, image.height) == (800, 600)
    assert Image.open(io.BytesIO(image.data)).format == "JPEG"


async def test_preprocessor_applies_exif_rotation() -> None:
    raw = Image.new("RGB", (1200, 600), "blue")
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90° clockwise to display
    out = io.BytesIO()
    raw.save(out, format="JPEG", exif=exif)

    image = await PillowImagePreprocessor(ImageSettings()).prepare(out.getvalue())

    assert (image.width, image.height) == (600, 1200)


@pytest.mark.parametrize(
    "data",
    [b"definitely not an image", png(Image.new("RGB", (200, 1000), "white"))],
)
async def test_preprocessor_rejects_unusable_images(data: bytes) -> None:
    with pytest.raises(ImageRejectedError):
        await PillowImagePreprocessor(ImageSettings()).prepare(data)
