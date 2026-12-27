"""Authenticated thumbnail rendering for the object browser grid."""

from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from app.services import thumbnails


def image_bytes(size: tuple[int, int] = (1000, 600), fmt: str = "PNG", mode: str = "RGB") -> bytes:
    buffer = io.BytesIO()
    color = (0, 128, 96, 255) if mode == "RGBA" else (0, 128, 96)
    Image.new(mode, size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def pdf_bytes() -> bytes:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument.new()
    document.new_page(612, 792)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def swift_stub(payload: bytes, content_type: str, size: int | None = None) -> MagicMock:
    swift = MagicMock()
    swift.get_object_metadata.return_value = {
        "content_type": content_type,
        "bytes": len(payload) if size is None else size,
        "etag": "etag-1",
    }
    swift.stream_object.return_value = (iter([payload]), content_type, len(payload))
    return swift


# ---------------------------------------------------------------------------
# render_thumbnail
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF"])
def test_renders_every_supported_image_format(fmt):
    thumbnail = thumbnails.render_thumbnail(
        image_bytes(fmt=fmt), f"image/{fmt.lower()}" if fmt != "JPEG" else "image/jpeg"
    )
    assert thumbnail is not None
    rendered = Image.open(io.BytesIO(thumbnail))
    assert rendered.format == "WEBP"
    assert max(rendered.size) == thumbnails.THUMBNAIL_EDGE


def test_preserves_transparency_of_an_rgba_source():
    source = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    source.putpixel((10, 10), (255, 0, 0, 255))
    buffer = io.BytesIO()
    source.save(buffer, format="PNG")

    thumbnail = thumbnails.render_thumbnail(buffer.getvalue(), "image/png")
    rendered = Image.open(io.BytesIO(thumbnail))
    assert rendered.mode in ("RGBA", "LA")
    assert rendered.convert("RGBA").getpixel((0, 0))[3] == 0


def test_renders_first_pdf_page():
    thumbnail = thumbnails.render_thumbnail(pdf_bytes(), "application/pdf")
    assert thumbnail is not None
    assert max(Image.open(io.BytesIO(thumbnail)).size) == thumbnails.THUMBNAIL_EDGE


def test_returns_none_for_undecodable_content():
    assert thumbnails.render_thumbnail(b"not an image at all", "image/png") is None
    assert thumbnails.render_thumbnail(b"%PDF-1.4 broken", "application/pdf") is None


def test_refuses_unsupported_and_oversized_sources():
    assert thumbnails.render_thumbnail(b"plain text", "text/plain") is None
    assert thumbnails.render_thumbnail(b"x" * (thumbnails.MAX_SOURCE_BYTES + 1), "image/png") is None


def test_eligibility_spans_the_documented_range():
    assert thumbnails.is_thumbnailable("image/tiff", 40 * 1024 * 1024)
    assert thumbnails.is_thumbnailable("image/bmp", thumbnails.MAX_SOURCE_BYTES)
    assert not thumbnails.is_thumbnailable("image/bmp", thumbnails.MAX_SOURCE_BYTES + 1)
    assert not thumbnails.is_thumbnailable("image/svg+xml", 1024)
    assert not thumbnails.is_thumbnailable("image/png", 0)


def test_refuses_decompression_bomb_dimensions():
    buffer = io.BytesIO()
    Image.new("L", (7000, 7000)).save(buffer, format="PNG")
    assert thumbnails.render_thumbnail(buffer.getvalue(), "image/png") is None


def open_thumbnail(data: bytes, content_type: str) -> Image.Image:
    thumbnail = thumbnails.render_thumbnail(data, content_type)
    assert thumbnail is not None
    rendered = Image.open(io.BytesIO(thumbnail))
    rendered.load()
    assert rendered.format == "WEBP"
    return rendered


def assert_close(actual: tuple[int, ...], expected: tuple[int, ...], tolerance: int = 12) -> None:
    """Compare decoded pixels, allowing for lossy JPEG and WebP encoding."""
    assert len(actual) == len(expected)
    assert all(abs(a - b) <= tolerance for a, b in zip(actual, expected, strict=True)), (actual, expected)


def test_keeps_aspect_ratio_and_does_not_enlarge_small_sources():
    assert open_thumbnail(image_bytes((1000, 500)), "image/png").size == (320, 160)
    assert open_thumbnail(image_bytes((40, 20)), "image/png").size == (40, 20)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "TIFF"])
def test_applies_exif_orientation(fmt):
    source = Image.new("RGB", (400, 200), (0, 0, 255))
    source.paste((255, 0, 0), (0, 0, 200, 200))
    exif = Image.Exif()
    exif[0x0112] = 6  # Shown rotated 90 degrees clockwise: the left half becomes the top half.
    buffer = io.BytesIO()
    source.save(buffer, format=fmt, exif=exif)

    rendered = open_thumbnail(buffer.getvalue(), f"image/{fmt.lower()}")
    assert rendered.size == (160, 320)
    assert_close(rendered.convert("RGB").getpixel((80, 40)), (255, 0, 0))
    assert_close(rendered.convert("RGB").getpixel((80, 280)), (0, 0, 255))


@pytest.mark.parametrize("fmt", ["GIF", "PNG", "WEBP", "TIFF"])
def test_renders_the_first_frame_of_a_multi_frame_source(fmt):
    frames = [Image.new("RGB", (64, 48), color) for color in ((255, 0, 0), (0, 0, 255), (0, 255, 0))]
    buffer = io.BytesIO()
    frames[0].save(buffer, format=fmt, save_all=True, append_images=frames[1:])
    with Image.open(io.BytesIO(buffer.getvalue())) as source:
        assert source.n_frames == 3

    rendered = open_thumbnail(buffer.getvalue(), f"image/{fmt.lower()}")
    assert getattr(rendered, "n_frames", 1) == 1
    assert_close(rendered.convert("RGB").getpixel((32, 24)), (255, 0, 0))


@pytest.mark.parametrize("fmt", ["GIF", "PNG"])
def test_preserves_palette_transparency(fmt):
    source = Image.new("P", (64, 64), 0)
    source.putpalette([0, 0, 0, 255, 0, 0])
    source.paste(1, (32, 0, 64, 64))
    buffer = io.BytesIO()
    source.save(buffer, format=fmt, transparency=0)

    rendered = open_thumbnail(buffer.getvalue(), f"image/{fmt.lower()}").convert("RGBA")
    assert rendered.getpixel((8, 32))[3] == 0
    assert_close(rendered.getpixel((56, 32)), (255, 0, 0, 255))


def test_downscaling_keeps_transparent_and_opaque_areas_apart():
    """Pillow 13 reduces RGBA sources in two steps when making a thumbnail."""
    source = Image.new("RGBA", (2000, 1000), (0, 255, 0, 0))
    source.paste((255, 0, 0, 255), (1000, 0, 2000, 1000))
    buffer = io.BytesIO()
    source.save(buffer, format="PNG")

    rendered = open_thumbnail(buffer.getvalue(), "image/png").convert("RGBA")
    assert rendered.size == (320, 160)
    assert rendered.getpixel((40, 80))[3] == 0
    assert_close(rendered.getpixel((280, 80)), (255, 0, 0, 255))


@pytest.mark.parametrize("compression", ["raw", "tiff_lzw", "tiff_adobe_deflate", "jpeg"])
def test_renders_compressed_tiff(compression):
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), (0, 128, 96)).save(buffer, format="TIFF", compression=compression)
    rendered = open_thumbnail(buffer.getvalue(), "image/tiff")
    assert rendered.size == (320, 240)
    assert_close(rendered.convert("RGB").getpixel((160, 120)), (0, 128, 96))


@pytest.mark.parametrize(
    ("mode", "color", "fmt", "expected"),
    [
        ("L", 128, "PNG", (128, 128, 128)),
        ("1", 1, "PNG", (255, 255, 255)),
        ("LA", (128, 255), "PNG", (128, 128, 128)),
        ("L", 128, "JPEG", (128, 128, 128)),
        ("CMYK", (0, 255, 255, 0), "JPEG", (255, 0, 0)),
    ],
)
def test_converts_other_color_modes(mode, color, fmt, expected):
    buffer = io.BytesIO()
    Image.new(mode, (64, 64), color).save(buffer, format=fmt)
    rendered = open_thumbnail(buffer.getvalue(), f"image/{fmt.lower()}")
    assert_close(rendered.convert("RGB").getpixel((32, 32)), expected)


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "BMP", "TIFF"])
def test_returns_none_for_a_truncated_source(fmt):
    noise = Image.effect_noise((256, 256), 80).convert("RGB")
    buffer = io.BytesIO()
    noise.save(buffer, format=fmt)
    data = buffer.getvalue()
    assert thumbnails.render_thumbnail(data, f"image/{fmt.lower()}") is not None
    assert thumbnails.render_thumbnail(data[: len(data) // 2], f"image/{fmt.lower()}") is None


def test_pixel_limit_is_inclusive(monkeypatch):
    monkeypatch.setattr(thumbnails, "MAX_IMAGE_PIXELS", 100 * 100)
    assert thumbnails.render_thumbnail(image_bytes((100, 100)), "image/png") is not None
    assert thumbnails.render_thumbnail(image_bytes((101, 100)), "image/png") is None


# ---------------------------------------------------------------------------
# GET /{container}/objects/{name}/thumbnail
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_thumbnail_endpoint_returns_webp(client, mock_conn):
    with patch("app.services.swift", swift_stub(image_bytes(), "image/png")):
        resp = await client.get("/api/v1/object-storage/test/objects/a.png/thumbnail")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "image/webp"
    assert resp.headers["cache-control"].startswith("private")
    assert Image.open(io.BytesIO(resp.content)).format == "WEBP"


@pytest.mark.asyncio
async def test_thumbnail_is_cached_per_etag(client, mock_conn):
    swift = swift_stub(image_bytes(), "image/png")
    with patch("app.services.swift", swift):
        first = await client.get("/api/v1/object-storage/test/objects/a.png/thumbnail")
        second = await client.get("/api/v1/object-storage/test/objects/a.png/thumbnail")

    assert first.status_code == 200 and second.status_code == 200
    assert first.content == second.content
    assert swift.stream_object.call_count == 1


@pytest.mark.asyncio
async def test_thumbnail_rejects_unsupported_type(client, mock_conn):
    with patch("app.services.swift", swift_stub(b"notes", "text/plain")):
        resp = await client.get("/api/v1/object-storage/test/objects/a.txt/thumbnail")
    assert resp.status_code == 415


@pytest.mark.asyncio
async def test_thumbnail_rejects_oversized_object_without_reading_it(client, mock_conn):
    swift = swift_stub(b"x", "image/png", size=thumbnails.MAX_SOURCE_BYTES + 1)
    with patch("app.services.swift", swift):
        resp = await client.get("/api/v1/object-storage/test/objects/big.png/thumbnail")
    assert resp.status_code == 413
    swift.stream_object.assert_not_called()


@pytest.mark.asyncio
async def test_thumbnail_reports_missing_object(client, mock_conn):
    from openstack.exceptions import HttpException

    swift = MagicMock()
    swift.get_object_metadata.side_effect = HttpException("not found", http_status=404)
    with patch("app.services.swift", swift):
        resp = await client.get("/api/v1/object-storage/test/objects/ghost.png/thumbnail")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_thumbnail_reports_outage_without_inventing_absence(client, mock_conn):
    """Swift 장애 시 404가 아닌 살균된 503."""
    from openstack.exceptions import HttpException

    swift = MagicMock()
    swift.get_object_metadata.side_effect = HttpException("PRIVATE_NATIVE_THUMBNAIL_BODY", http_status=503)
    with patch("app.services.swift", swift):
        resp = await client.get("/api/v1/object-storage/test/objects/ghost.png/thumbnail")
    assert resp.status_code == 503
    assert "PRIVATE_NATIVE_THUMBNAIL_BODY" not in resp.text


@pytest.mark.asyncio
async def test_thumbnail_reports_undecodable_object(client, mock_conn):
    with patch("app.services.swift", swift_stub(b"corrupt bytes", "image/png")):
        resp = await client.get("/api/v1/object-storage/test/objects/broken.png/thumbnail")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_thumbnail_handles_nested_object_paths(client, mock_conn):
    swift = swift_stub(image_bytes(), "image/png")
    with patch("app.services.swift", swift):
        resp = await client.get("/api/v1/object-storage/test/objects/docs/2026/a.png/thumbnail")

    assert resp.status_code == 200
    assert swift.get_object_metadata.call_args[0][2] == "docs/2026/a.png"
