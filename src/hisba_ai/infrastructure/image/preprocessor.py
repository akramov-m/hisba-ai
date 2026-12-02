"""Pillow implementation of ``ImagePreprocessor``."""

import asyncio
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from hisba_ai.domain.errors import ImageRejectedError
from hisba_ai.domain.ports import PreparedImage


@dataclass(frozen=True, slots=True)
class ImageSettings:
    # ~1.15 MP: the long side the vision model actually uses; larger images only cost tokens.
    max_side: int = 1568
    min_side: int = 300  # below this, price digits are not readable
    jpeg_quality: int = 85
    max_pixels: int = 40_000_000  # decompression-bomb guard


class PillowImagePreprocessor:
    """Upright (EXIF), RGB, downscaled JPEG. CPU work runs in a thread to keep the loop free."""

    def __init__(self, settings: ImageSettings) -> None:
        self._settings = settings

    async def prepare(self, data: bytes) -> PreparedImage:
        return await asyncio.to_thread(self._prepare, data)

    def _prepare(self, data: bytes) -> PreparedImage:
        s = self._settings
        try:
            with Image.open(io.BytesIO(data)) as raw:
                if raw.width * raw.height > s.max_pixels:
                    raise ImageRejectedError("image is too large")
                image = ImageOps.exif_transpose(raw).convert("RGB")
        except (UnidentifiedImageError, OSError) as e:
            raise ImageRejectedError("file is not a readable image") from e

        if min(image.size) < s.min_side:
            raise ImageRejectedError(
                f"image is too small ({image.width}x{image.height}); "
                f"the short side must be at least {s.min_side}px"
            )
        image.thumbnail((s.max_side, s.max_side), Image.Resampling.LANCZOS)

        out = io.BytesIO()
        image.save(out, format="JPEG", quality=s.jpeg_quality, optimize=True)
        return PreparedImage(
            data=out.getvalue(), media_type="image/jpeg", width=image.width, height=image.height
        )
