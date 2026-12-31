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
    ocr_text: str = ""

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


# Documents and images share the single-attachment contract, but documents are
# never sent as binary to the inference backend.
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_ENCODED = 4 * ((MAX_DOCUMENT_BYTES + 2) // 3)
DOCUMENT_MIMES = {
    ".pdf": ("application/pdf", "pdf"),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    ".csv": ("text/csv", "csv"),
    ".txt": ("text/plain", "txt"), ".text": ("text/plain", "txt"),
    ".md": ("text/markdown", "md"), ".markdown": ("text/markdown", "md"),
    ".json": ("application/json", "json"),
}

@dataclass(frozen=True)
class DocumentAttachment:
    name: str
    mime: str
    data: bytes
    text: str
    truncated: bool
    ocr_pages: tuple
    warnings: bool
    width: int = 0
    height: int = 0
    ocr_completed: tuple = ()
    ocr_issue: str = ""

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()

    @property
    def notice(self):
        notices=[]
        if self.truncated:
            notices.append("Documento analizzato solo in parte (limite di estrazione).")
        if self.ocr_pages:
            notices.append("Pagine non lette o lette solo in parte con OCR: "+", ".join(map(str,self.ocr_pages))+".")
        if self.ocr_completed:
            notices.append("Testo OCR (Apple Vision, da verificare) nelle pagine: "+", ".join(map(str,self.ocr_completed))+".")
        if self.ocr_issue:
            notices.append(self.ocr_issue)
        if self.warnings and not notices:
            notices.append("L'estrazione ha segnalato possibili contenuti non leggibili.")
        return " ".join(notices)


def parse_attachments(raw):
    if not isinstance(raw,list) or len(raw)>1:
        raise ValueError("È ammesso un solo allegato per messaggio.")
    if not raw:
        return ()
    obj=raw[0]
    if not isinstance(obj,dict) or set(obj)!={"name","mime","data"}:
        raise ValueError("Allegato non valido.")
    if obj["mime"] in MIMES.values():
        return parse_images(raw)
    from pathlib import Path
    import json
    import subprocess
    import sys
    name,mime,encoded=obj["name"],obj["mime"],obj["data"]
    if not isinstance(name,str) or not 1<=len(name.strip())<=120:
        raise ValueError("Nome allegato non valido.")
    name=unicodedata.normalize("NFC",name.strip())
    if "/" in name or "\\" in name or any(unicodedata.category(c).startswith("C") for c in name):
        raise ValueError("Nome allegato non valido.")
    expected=DOCUMENT_MIMES.get(Path(name).suffix.lower())
    if not expected or mime not in (expected[0],"application/octet-stream"):
        raise ValueError("Formato documento non supportato o MIME incoerente.")
    if not isinstance(encoded,str) or not 1<=len(encoded)<=MAX_ATTACHMENT_ENCODED:
        raise ValueError("Documento troppo grande (massimo 10 MiB).")
    try:
        data=base64.b64decode(encoded,validate=True)
    except (ValueError,TypeError):
        raise ValueError("Codifica documento non valida.") from None
    if not 1<=len(data)<=MAX_DOCUMENT_BYTES:
        raise ValueError("Documento vuoto o troppo grande (massimo 10 MiB).")
    try:
        worker=subprocess.run([sys.executable,"-m","app.document_tool"],
            input=json.dumps(name).encode()+b"\n"+data,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=30,check=True,
            cwd=Path(__file__).resolve().parent.parent)
        if len(worker.stdout)>256000:
            raise ValueError("Risultato estrazione troppo grande.")
        result=json.loads(worker.stdout)
    except subprocess.TimeoutExpired:
        raise ValueError("Tempo massimo di estrazione superato (30 secondi).") from None
    except (OSError,subprocess.CalledProcessError,UnicodeError,ValueError):
        raise ValueError("Estrazione documentale non riuscita.") from None
    if result.get("error"):
        raise ValueError(result["error"])
    if result.get("format")!=expected[1]:
        raise ValueError("Il contenuto non corrisponde all'estensione del documento.")
    return (DocumentAttachment(name,expected[0],data,result["text"],result["truncated"],
                               tuple(result["ocr_pages"]),result["warnings"]),)
