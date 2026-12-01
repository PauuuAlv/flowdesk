"""Archivos adjuntos privados (comprobantes de pago, evidencias de entrega).

Se guardan en MEDIA_ROOT/<carpeta>/<tenant>/ con un nombre generado; la base
de datos conserva la ruta relativa, el nombre original, el tipo y el tamaño.
Nunca se sirven de forma pública: siempre pasan por un endpoint con permisos.
"""
import uuid
from pathlib import Path
from urllib.parse import quote as url_quote

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# Tipo permitido -> (extensión, firma con la que debe iniciar el archivo).
ALLOWED_TYPES = {
    "application/pdf": (".pdf", b"%PDF-"),
    "image/jpeg": (".jpg", bytes.fromhex("ffd8ff")),
    "image/png": (".png", bytes.fromhex("89504e470d0a1a0a")),
    "image/webp": (".webp", b"RIFF"),
}


def root(folder: str) -> Path:
    return Path(settings.MEDIA_ROOT).resolve() / folder


def clean_filename(name: str | None, extension: str, fallback: str = "archivo") -> str:
    """Nombre original sin carpetas ni caracteres de control."""
    base = Path((name or "").replace("\\", "/")).name
    base = "".join(ch for ch in base if ch.isprintable() and ch not in "/\\").strip()
    return (base or f"{fallback}{extension}")[-255:]


# Documentos de oficina (adjuntos de clientes, contratos, tickets…). Los
# formatos modernos de Office son ZIP; los antiguos, OLE; el texto no tiene
# firma y se valida que no traiga bytes nulos.
ZIP, OLE = b"PK\x03\x04", bytes.fromhex("d0cf11e0a1b11ae1")
DOCUMENT_TYPES = {
    **ALLOWED_TYPES,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx", ZIP),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx", ZIP),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (".pptx", ZIP),
    "application/msword": (".doc", OLE),
    "application/vnd.ms-excel": (".xls", OLE),
    "text/plain": (".txt", b""),
    "text/csv": (".csv", b""),
}


async def read_validated(upload: UploadFile, allowed: dict | None = None) -> tuple[bytes, str, str]:
    """Lee y valida el archivo. Devuelve (contenido, tipo, extensión).

    415 si el tipo no se acepta, 413 si pasa de 10 MB y 422 si el contenido no
    corresponde al tipo declarado (por ejemplo, un ejecutable renombrado).
    """
    allowed = allowed or ALLOWED_TYPES
    content_type = (upload.content_type or "").split(";")[0].strip().lower()
    kind = allowed.get(content_type)
    if not kind:
        raise HTTPException(415, "File type not allowed")
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File exceeds 10 MB")
    extension, signature = kind
    valid = bool(content) and content.startswith(signature)
    if extension == ".webp":
        valid = valid and content[8:12] == b"WEBP"
    if extension in (".txt", ".csv"):
        valid = bool(content) and b"\x00" not in content
    if not valid:
        raise HTTPException(422, "File content does not match its type")
    return content, content_type, extension


def save(folder: str, tenant_id, owner_id, content: bytes, extension: str) -> str:
    """Escribe el archivo y devuelve su ruta relativa a la carpeta."""
    directory = root(folder) / str(tenant_id)
    directory.mkdir(parents=True, exist_ok=True)
    relative = f"{tenant_id}/{owner_id}-{uuid.uuid4().hex[:8]}{extension}"
    destination = root(folder) / relative
    temporary = destination.with_suffix(".tmp")
    temporary.write_bytes(content)
    temporary.replace(destination)
    return relative


def resolve(folder: str, relative: str | None) -> Path | None:
    """Ruta absoluta del archivo, sin permitir salir de la carpeta."""
    if not relative:
        return None
    base = root(folder)
    path = (base / relative).resolve()
    return path if base in path.parents else None


def delete(folder: str, relative: str | None) -> None:
    path = resolve(folder, relative)
    if path and path.exists():
        path.unlink()


def file_response(folder: str, relative: str | None, filename: str | None, content_type: str | None) -> FileResponse:
    path = resolve(folder, relative)
    if not path or not path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(
        path,
        media_type=content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{url_quote(filename or path.name)}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
