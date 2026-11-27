"""OCR pipeline service: validation, SHA-256 disk persistence, extraction, and bridges."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image
from pypdf import PdfReader

from app.context.service import ContextManager
from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError, PayloadTooLargeError, ProviderError
from app.observability.tracer import ObservabilityService
from app.providers.ocr_client import OCRClient
from app.storage.db import DatabaseManager
from app.wiki.service import WikiService

_IMAGE_EXT_TO_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
}
_ALLOWED_EXTS = frozenset({*_IMAGE_EXT_TO_MIME.keys(), ".pdf"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class OCRService:
    """Orchestrates OCR file validation, SHA-256 storage, extraction, and Wiki/Context bridges."""

    def __init__(
        self,
        db: DatabaseManager,
        settings: Settings,
        ocr_client: OCRClient,
        wiki_service: WikiService,
        context_manager: ContextManager,
        tracer: ObservabilityService,
    ) -> None:
        self.db = db
        self.settings = settings
        self.ocr_client = ocr_client
        self.wiki_service = wiki_service
        self.context_manager = context_manager
        self.tracer = tracer

    @staticmethod
    def _validate_file_bytes(
        filename: str,
        content_bytes: bytes,
        mime_type: str | None,
        max_upload_bytes: int,
    ) -> tuple[str, str, str]:
        if len(content_bytes) == 0:
            raise BadRequestError("Uploaded file is empty.")
        if len(content_bytes) > max_upload_bytes:
            raise PayloadTooLargeError(
                f"File exceeds max upload size ({max_upload_bytes} bytes).",
                details={
                    "max_upload_bytes": max_upload_bytes,
                    "size_bytes": len(content_bytes),
                },
            )

        safe_name = Path(filename or "upload").name
        ext = Path(safe_name).suffix.lower()
        if ext not in _ALLOWED_EXTS:
            raise BadRequestError(
                f"Unsupported OCR file extension '{ext or '<none>'}'.",
                details={"allowed_extensions": sorted(_ALLOWED_EXTS)},
            )

        expected_mime = "application/pdf" if ext == ".pdf" else _IMAGE_EXT_TO_MIME[ext]
        clean_mime = (mime_type or "").split(";")[0].strip().lower()
        if clean_mime and clean_mime != "application/octet-stream":
            if ext == ".pdf" and clean_mime != "application/pdf":
                raise BadRequestError(
                    f"MIME type '{clean_mime}' does not match PDF extension.",
                    details={"filename": safe_name, "mime_type": clean_mime},
                )
            if ext != ".pdf" and not clean_mime.startswith("image/"):
                raise BadRequestError(
                    f"MIME type '{clean_mime}' does not match image extension '{ext}'.",
                    details={"filename": safe_name, "mime_type": clean_mime},
                )
        resolved_mime = (
            clean_mime
            if (clean_mime and clean_mime != "application/octet-stream")
            else expected_mime
        )

        if ext == ".pdf":
            if not content_bytes.lstrip().startswith(b"%PDF-"):
                raise BadRequestError("Invalid or corrupted PDF file.")
            try:
                reader = PdfReader(io.BytesIO(content_bytes))
                _ = len(reader.pages)
            except Exception as exc:
                raise BadRequestError(
                    f"Invalid or corrupted PDF file: {exc}",
                    details={"filename": safe_name},
                ) from exc
        else:
            try:
                with Image.open(io.BytesIO(content_bytes)) as img:
                    img.verify()
            except Exception as exc:
                raise BadRequestError(
                    f"Invalid or corrupted image file: {exc}",
                    details={"filename": safe_name},
                ) from exc

        return safe_name, ext, resolved_mime

    async def extract_upload(
        self,
        *,
        filename: str,
        content_bytes: bytes,
        mime_type: str | None = None,
        engine: str | None = None,
        languages: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        safe_name, ext, resolved_mime = await asyncio.to_thread(
            self._validate_file_bytes,
            filename,
            content_bytes,
            mime_type,
            self.settings.max_upload_bytes,
        )

        active_profile = await self.ocr_client.registry.get_active_profile("ocr")
        resolved_engine = (engine or "").strip() or str(active_profile["provider_type"])
        available = self.ocr_client.available_engines()
        if resolved_engine not in available:
            raise BadRequestError(
                f"Unknown OCR engine '{resolved_engine}'.",
                details={"available_engines": available},
            )

        resolved_langs = (languages or "").strip() or str(
            active_profile.get("languages") or "ch,en"
        )

        clean_session_id = (session_id or "").strip() or None
        if clean_session_id is not None:
            await self.context_manager.get_session(clean_session_id)

        file_sha256 = hashlib.sha256(content_bytes).hexdigest()
        uploads_dir = self.settings.resolved_uploads_dir
        uploads_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = uploads_dir / f"{file_sha256}{ext}"
        if not artifact_path.exists():
            await asyncio.to_thread(artifact_path.write_bytes, content_bytes)

        job_id = str(uuid.uuid4())
        now = _now_iso()

        async with self.tracer.start_span(
            "ocr.job",
            "chain",
            provider=resolved_engine,
            session_id=clean_session_id,
            inputs={
                "filename": safe_name,
                "mime_type": resolved_mime,
                "size_bytes": len(content_bytes),
                "engine": resolved_engine,
            },
        ) as span:
            trace_id = span.trace_id
            try:
                if ext == ".pdf" and resolved_engine in ("rapidocr", "tesseract", "pypdf"):
                    run_profile = dict(active_profile)
                    run_extra = (
                        dict(run_profile.get("extra"))
                        if isinstance(run_profile.get("extra"), dict)
                        else {}
                    )
                    run_extra["fallback_engine"] = resolved_engine
                    run_profile["extra"] = run_extra
                    run_profile["provider_type"] = "pypdf"
                    ocr_res = await self.ocr_client.extract(
                        content_bytes,
                        filename=safe_name,
                        mime_type=resolved_mime,
                        engine="pypdf",
                        languages=resolved_langs,
                        profile=run_profile,
                        parent_span=span,
                    )
                    reported_engine = resolved_engine
                else:
                    run_profile = dict(active_profile)
                    run_profile["provider_type"] = resolved_engine
                    if (
                        engine
                        and engine.strip()
                        and engine.strip() != active_profile["provider_type"]
                    ):
                        run_profile["model"] = resolved_engine
                    ocr_res = await self.ocr_client.extract(
                        content_bytes,
                        filename=safe_name,
                        mime_type=resolved_mime,
                        engine=resolved_engine,
                        languages=resolved_langs,
                        profile=run_profile,
                        parent_span=span,
                    )
                    reported_engine = ocr_res.engine
            except ProviderError as exc:
                await self.db.execute(
                    """
                    INSERT INTO ocr_jobs (
                        id, filename, mime_type, file_size_bytes, file_sha256, file_path,
                        engine, languages, status, extracted_text, blocks_json,
                        mean_confidence, char_count, latency_ms, error_message,
                        session_id, trace_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'failed', '', '[]', 0.0, 0, 0.0, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        safe_name,
                        resolved_mime,
                        len(content_bytes),
                        file_sha256,
                        str(artifact_path),
                        resolved_engine,
                        resolved_langs,
                        exc.message,
                        clean_session_id,
                        trace_id,
                        now,
                    ),
                )
                span.set_error(exc.message)
                raise

            blocks_payload = [
                {"text": b.text, "confidence": b.confidence, "page": b.page}
                for b in ocr_res.blocks
            ]
            await self.db.execute(
                """
                INSERT INTO ocr_jobs (
                    id, filename, mime_type, file_size_bytes, file_sha256, file_path,
                    engine, languages, status, extracted_text, blocks_json,
                    mean_confidence, char_count, latency_ms, error_message,
                    session_id, trace_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    job_id,
                    safe_name,
                    resolved_mime,
                    len(content_bytes),
                    file_sha256,
                    str(artifact_path),
                    reported_engine,
                    resolved_langs,
                    ocr_res.text,
                    json.dumps(blocks_payload, ensure_ascii=False),
                    float(ocr_res.mean_confidence),
                    int(ocr_res.char_count),
                    float(ocr_res.latency_ms),
                    clean_session_id,
                    trace_id,
                    now,
                ),
            )
            span.set_outputs(
                {
                    "job_id": job_id,
                    "engine": reported_engine,
                    "char_count": ocr_res.char_count,
                    "mean_confidence": ocr_res.mean_confidence,
                }
            )

        return await self.get_job(job_id)

    async def list_jobs(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT * FROM ocr_jobs
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (int(limit), int(offset)),
        )
        return [self._job_row_to_dict(r) for r in rows]

    async def get_job(self, job_id: str) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM ocr_jobs WHERE id = ?", (job_id,))
        if row is None:
            raise NotFoundError(f"OCR job '{job_id}' not found.")
        return self._job_row_to_dict(row)

    async def send_to_wiki(
        self,
        job_id: str,
        *,
        title: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        job = await self.get_job(job_id)
        if job["status"] != "completed" or not str(job["text"]).strip():
            raise BadRequestError("OCR job has no extracted text to ingest into Wiki.")
        resolved_title = (title or "").strip() or Path(job["filename"]).stem or job["filename"]
        doc = await self.wiki_service.ingest_text(
            title=resolved_title,
            content=job["text"],
            source_type="ocr",
            source_ref=job_id,
            tags=tags,
        )
        return {
            "document_id": doc["document_id"],
            "chunk_count": doc["chunk_count"],
        }

    async def send_to_context(
        self,
        job_id: str,
        *,
        session_id: str,
        label: str | None = None,
    ) -> dict[str, Any]:
        job = await self.get_job(job_id)
        if job["status"] != "completed" or not str(job["text"]).strip():
            raise BadRequestError("OCR job has no extracted text to attach to Context.")
        att_title = (label or "").strip() or job["filename"]
        att = await self.context_manager.add_attachment(
            session_id,
            source_type="ocr",
            title=att_title,
            content=job["text"],
            source_id=job_id,
            is_pinned=True,
        )
        return {
            "attachment_id": att["id"],
            "session_id": session_id,
            "token_estimate": att["token_estimate"],
        }

    @staticmethod
    def _job_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "filename": str(row["filename"]),
            "mime_type": str(row["mime_type"]),
            "file_size_bytes": int(row["file_size_bytes"]),
            "file_sha256": str(row["file_sha256"]),
            "file_path": str(row["file_path"]),
            "engine": str(row["engine"]),
            "languages": str(row["languages"]),
            "status": str(row["status"]),
            "text": str(row["extracted_text"]),
            "blocks": json.loads(row["blocks_json"] or "[]"),
            "mean_confidence": float(row["mean_confidence"]),
            "char_count": int(row["char_count"]),
            "latency_ms": float(row["latency_ms"]),
            "error_message": row["error_message"],
            "session_id": row["session_id"],
            "trace_id": row["trace_id"],
            "created_at": str(row["created_at"]),
        }
