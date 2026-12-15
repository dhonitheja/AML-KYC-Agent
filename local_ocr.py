"""Bounded local OCR for synthetic, labelled PNG and JPEG pages."""
from io import BytesIO
import subprocess
from threading import BoundedSemaphore

from PIL import Image

SLOTS = BoundedSemaphore(2)
MAX_BYTES = 3 * 1024 * 1024


def extract_page(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Expected a PNG or JPEG up to 3 MiB")
    if not SLOTS.acquire(blocking=False):
        raise RuntimeError("OCR busy")
    try:
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > 6_000_000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Expected a single page up to six megapixels")
            clean = BytesIO()
            image.convert("L").save(clean, format="PPM")
        result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
                                input=clean.getvalue(), capture_output=True, timeout=12, check=True)
        text = result.stdout.decode("utf-8").strip()
        if not text or len(text) > 4096:
            raise ValueError("Check page quality or use manual entry")
        return text
    except FileNotFoundError as exc:
        raise RuntimeError("OCR unavailable") from exc
    except (Image.DecompressionBombError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Unable to read this page") from exc
    finally:
        SLOTS.release()
