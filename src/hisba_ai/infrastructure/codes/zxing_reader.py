"""zxing-cpp implementation of ``CodeReader`` (QR, DataMatrix, EAN, ...). Free and offline."""

import asyncio
import io
import logging

import zxingcpp
from PIL import Image

logger = logging.getLogger(__name__)


class ZxingCodeReader:
    async def read(self, data: bytes) -> list[str]:
        return await asyncio.to_thread(self._read, data)

    @staticmethod
    def _read(data: bytes) -> list[str]:
        try:
            with Image.open(io.BytesIO(data)) as pil:
                results = zxingcpp.read_barcodes(pil.convert("RGB"))
        except Exception:
            # A decoder failure must never fail the check: the photo still goes to the model.
            logger.exception("barcode decoding failed")
            return []
        texts: list[str] = [r.text for r in results if r.text]
        return texts
