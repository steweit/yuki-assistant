"""Bounded image ingress. No disk, network or model calls during validation."""
import base64
import hashlib
import io
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_PIXELS = 8_000_000
MAX_IMAGE_SIDE = 4096
MODEL_SIDE = 2048
MAX_ENCODED = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
MIMES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}

@dataclass(frozen=True)
class ImageAttachment:
    name: str
    mime: str
    data: bytes
    width: int
    height: int

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()

    def model_part(self):
        return {"type": "image_url", "image_url": {
            "url": "data:" + self.mime + ";base64," + base64.b64encode(self.data).decode("ascii")}}

def local_endpoint(url):
    p = urlsplit(url)
    if (p.scheme not in ("http", "https") or p.hostname not in ("localhost", "127.0.0.1", "::1")
        or p.username or p.password or p.query or p.fragment):
        raise ValueError("Gli allegati sono ammessi solo con un motore di inferenza locale (loopback).")
    return url

def parse_images(raw):
    if not isinstance(raw, list) or len(raw) > 1:
        raise ValueError("Per ora è ammessa una sola immagine per messaggio.")
    if not raw:
        return ()
    obj = raw[0]
    if not isinstance(obj, dict) or set(obj) != {"name", "mime", "data"}:
        raise ValueError("Allegato non valido.")
    name, mime, encoded = obj["name"], obj["mime"], obj["data"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError("Nome allegato non valido.")
    name = unicodedata.normalize("NFC", name.strip())
    if name in (".", "..") or "/" in name or "\\" in name or any(unicodedata.category(c).startswith("C") for c in name):
        raise ValueError("Nome allegato non valido.")
    if mime not in tuple(MIMES.values()) or not isinstance(encoded, str) or not 1 <= len(encoded) <= MAX_ENCODED:
        raise ValueError("Immagine non valida o superiore a 4 MiB (PNG, JPEG, WEBP).")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        raise ValueError("Codifica immagine non valida.") from None
    if not 1 <= len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("Immagine non valida o superiore a 4 MiB.")
    return (normalize_image(name, mime, data),)

def normalize_image(name, mime, data):
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError:
        raise ValueError("Serve Pillow nell'ambiente Python di Yukikoe per gli allegati.") from None
    try:
        with Image.open(io.BytesIO(data), formats=list(MIMES)) as im:
            if MIMES.get(im.format) != mime:
                raise ValueError("Il formato dichiarato non corrisponde all'immagine.")
            w, h = im.size
            if (not 1 <= w <= MAX_IMAGE_SIDE or not 1 <= h <= MAX_IMAGE_SIDE
                or w*h > MAX_IMAGE_PIXELS or getattr(im, "n_frames", 1) != 1):
                raise ValueError("Immagine troppo grande o animata (max 4096 px per lato, 8 MP).")
            im.verify()
        with Image.open(io.BytesIO(data), formats=list(MIMES)) as im:
            im.load()
            oriented = ImageOps.exif_transpose(im)
            oriented.thumbnail((MODEL_SIDE, MODEL_SIDE), Image.Resampling.LANCZOS)
            # New pixel buffer: no EXIF, GPS, ICC, text chunks or appended original bytes.
            rgba = oriented.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            out = io.BytesIO()
            if mime == "image/jpeg":
                clean.save(out, format="JPEG", quality=92, subsampling=0)
                final_mime = "image/jpeg"
            else:
                clean.save(out, format="PNG")
                final_mime = "image/png"
            normalized = out.getvalue()
            if not normalized or len(normalized) > MAX_IMAGE_BYTES:
                raise ValueError("Immagine normalizzata troppo grande; riduci la risoluzione.")
            return ImageAttachment(name, final_mime, normalized, *clean.size)
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("File immagine non leggibile o non sicuro.") from None
