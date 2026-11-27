"""Local OCR provider adapters: RapidOCR (CPU ONNX), PyPDF (+ scanned fallback), Tesseract."""

from __future__ import annotations

import asyncio
import csv
import io
import os
import shutil
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader

from app.core.errors import ProviderError
from app.core.logging import redact_text
from app.observability.tracer import SpanHandle
from app.providers.ocr_client import BaseOCRProvider, OCRBlock, OCRResult

if TYPE_CHECKING:
    from app.providers.ocr_client import OCRClient


class RapidOCRProvider(BaseOCRProvider):
    """Offline CPU ONNX RapidOCR adapter with lazy initialization."""

    name = "rapidocr"

    def __init__(self) -> None:
        self._engine: Any = None
        self._init_lock = threading.Lock()

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        with self._init_lock:
            if self._engine is not None:
                return self._engine
            try:
                from rapidocr import RapidOCR

                self._engine = RapidOCR()
            except Exception as exc:
                detail = redact_text(str(exc) or type(exc).__name__)
                raise ProviderError(
                    f"Failed to initialize RapidOCR engine: {detail}",
                    details={"provider": self.name},
                ) from exc
        return self._engine

    def _run_sync(self, content_bytes: bytes) -> list[OCRBlock]:
        try:
            with Image.open(io.BytesIO(content_bytes)) as img:
                rgb = img.convert("RGB")
                arr = np.asarray(rgb)
        except Exception as exc:
            raise ProviderError(
                f"RapidOCR failed to decode image bytes: {redact_text(str(exc))}",
                details={"provider": self.name},
            ) from exc

        engine = self._get_engine()
        try:
            res = engine(arr)
        except Exception as exc:
            raise ProviderError(
                f"RapidOCR inference failed: {redact_text(str(exc))}",
                details={"provider": self.name},
            ) from exc

        blocks: list[OCRBlock] = []
        if res is None:
            return blocks

        # RapidOCR 3.x returns RapidOCROutput with .txts and .scores
        if hasattr(res, "txts"):
            txts = getattr(res, "txts", None) or []
            scores = getattr(res, "scores", None) or []
            for idx, txt in enumerate(txts):
                clean = str(txt).strip()
                if not clean:
                    continue
                conf = float(scores[idx]) if idx < len(scores) else 0.9
                blocks.append(OCRBlock(text=clean, confidence=round(conf, 4), page=1))
            return blocks

        # Fallback for tuple-style outputs [(box, text, score), ...]
        raw_items = res[0] if isinstance(res, tuple) and res else res
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, (list, tuple)) and len(item) >= 3:
                    clean = str(item[1]).strip()
                    if clean:
                        blocks.append(
                            OCRBlock(text=clean, confidence=round(float(item[2]), 4), page=1)
                        )
        return blocks

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        if mime_type == "application/pdf" or filename.lower().endswith(".pdf"):
            raise ProviderError(
                "RapidOCR operates on raster images; route PDFs through PyPDF.",
                details={"provider": self.name, "filename": filename},
            )
        start_perf = time.perf_counter()
        blocks = await asyncio.to_thread(self._run_sync, content_bytes)
        text = "\n".join(b.text for b in blocks).strip()
        mean_conf = round(sum(b.confidence for b in blocks) / len(blocks), 4) if blocks else 0.0
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return OCRResult(
            text=text,
            blocks=blocks,
            mean_confidence=mean_conf,
            engine=self.name,
            latency_ms=latency_ms,
            char_count=len(text),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        start_perf = time.perf_counter()
        try:
            await asyncio.to_thread(self._get_engine)
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            return {
                "healthy": True,
                "latency_ms": latency_ms,
                "message": "RapidOCR CPU ONNX engine ready.",
                "model": str(profile.get("model") or "rapidocr-ppocrv6"),
            }
        except ProviderError as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": exc.message,
                "model": str(profile.get("model") or "rapidocr-ppocrv6"),
            }


class TesseractOCRProvider(BaseOCRProvider):
    """Tesseract CLI OCR adapter using async subprocess execution."""

    name = "tesseract"

    def __init__(self) -> None:
        self._cached_langs: set[str] | None = None

    @staticmethod
    def _find_binary() -> str | None:
        env_cmd = os.environ.get("AGENT_HUB_TESSERACT_CMD", "").strip()
        if env_cmd and Path(env_cmd).exists():
            return env_cmd
        on_path = shutil.which("tesseract")
        if on_path:
            return on_path
        win_default = Path(r"F:\tesseract\tesseract.exe")
        if win_default.exists():
            return str(win_default)
        return None

    async def _list_langs(self, binary: str) -> set[str]:
        if self._cached_langs is not None:
            return self._cached_langs
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                "--list-langs",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=10.0)
            lines = stdout_b.decode("utf-8", errors="replace").splitlines()
            langs = {
                line.strip()
                for line in lines
                if line.strip() and not line.lower().startswith("list of available")
            }
            self._cached_langs = langs
            return langs
        except Exception:
            return set()

    @staticmethod
    def _map_languages(languages: str, available: set[str]) -> str:
        raw_parts = [p.strip().lower() for p in languages.replace("+", ",").split(",") if p.strip()]
        mapped: list[str] = []
        for part in raw_parts:
            if part in {"ch", "zh", "zh-cn", "chi_sim", "chinese"}:
                cand = "chi_sim"
            elif part in {"en", "eng", "english"}:
                cand = "eng"
            else:
                cand = part
            if (not available or cand in available) and cand not in mapped:
                mapped.append(cand)
        if not mapped:
            if "eng" in available or not available:
                return "eng"
            return next(iter(sorted(available)))
        return "+".join(mapped)

    @staticmethod
    def _normalize_image_to_png(content_bytes: bytes) -> bytes:
        with Image.open(io.BytesIO(content_bytes)) as img:
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
            return buf.getvalue()

    @staticmethod
    def _parse_tsv(tsv_text: str) -> list[OCRBlock]:
        reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t")
        lines: dict[tuple[str, str, str, str], list[tuple[str, float]]] = {}
        for row in reader:
            txt = (row.get("text") or "").strip()
            if not txt:
                continue
            try:
                conf_raw = float(row.get("conf") or -1)
            except ValueError:
                conf_raw = -1.0
            key = (
                str(row.get("page_num") or "1"),
                str(row.get("block_num") or "0"),
                str(row.get("par_num") or "0"),
                str(row.get("line_num") or "0"),
            )
            conf_norm = max(0.0, min(1.0, conf_raw / 100.0)) if conf_raw >= 0 else 0.85
            lines.setdefault(key, []).append((txt, conf_norm))

        blocks: list[OCRBlock] = []
        for entries in lines.values():
            line_text = " ".join(t for t, _ in entries).strip()
            if not line_text:
                continue
            avg_conf = sum(c for _, c in entries) / len(entries)
            blocks.append(OCRBlock(text=line_text, confidence=round(avg_conf, 4), page=1))
        return blocks

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        if mime_type == "application/pdf" or filename.lower().endswith(".pdf"):
            raise ProviderError(
                "Tesseract operates on raster images; route PDFs through PyPDF.",
                details={"provider": self.name, "filename": filename},
            )
        binary = self._find_binary()
        if not binary:
            raise ProviderError(
                "Tesseract binary not found on PATH or AGENT_HUB_TESSERACT_CMD.",
                details={"provider": self.name},
            )
        start_perf = time.perf_counter()
        try:
            png_bytes = await asyncio.to_thread(self._normalize_image_to_png, content_bytes)
        except Exception as exc:
            raise ProviderError(
                f"Tesseract failed to decode image bytes: {redact_text(str(exc))}",
                details={"provider": self.name},
            ) from exc

        available_langs = await self._list_langs(binary)
        lang_arg = self._map_languages(languages, available_langs)
        timeout_s = float(profile.get("timeout_s", 60.0))

        proc = await asyncio.create_subprocess_exec(
            binary,
            "stdin",
            "stdout",
            "-l",
            lang_arg,
            "--psm",
            "6",
            "tsv",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(input=png_bytes),
                timeout=timeout_s,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise ProviderError(
                f"Tesseract OCR timed out after {timeout_s}s.",
                details={"provider": self.name},
            ) from exc

        if proc.returncode != 0:
            err_text = stderr_b.decode("utf-8", errors="replace").strip()
            raise ProviderError(
                f"Tesseract exited with code {proc.returncode}: {redact_text(err_text[:300])}",
                details={"provider": self.name},
            )

        tsv_text = stdout_b.decode("utf-8", errors="replace")
        blocks = self._parse_tsv(tsv_text)
        text = "\n".join(b.text for b in blocks).strip()
        mean_conf = round(sum(b.confidence for b in blocks) / len(blocks), 4) if blocks else 0.0
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return OCRResult(
            text=text,
            blocks=blocks,
            mean_confidence=mean_conf,
            engine=self.name,
            latency_ms=latency_ms,
            char_count=len(text),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "tesseract-cli")
        binary = self._find_binary()
        if not binary:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": "Tesseract binary not found on PATH.",
                "model": model,
            }
        start_perf = time.perf_counter()
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            first_line = stdout_b.decode("utf-8", errors="replace").splitlines()[0].strip()
            langs = await self._list_langs(binary)
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            return {
                "healthy": proc.returncode == 0,
                "latency_ms": latency_ms,
                "message": f"{first_line} (langs={','.join(sorted(langs)) or 'default'})",
                "model": model,
            }
        except Exception as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": redact_text(str(exc) or type(exc).__name__),
                "model": model,
            }


class PyPDFOCRProvider(BaseOCRProvider):
    """PDF text extractor with embedded-image & pypdfium2 rendered-page OCR fallback."""

    name = "pypdf"

    def __init__(self, ocr_client: OCRClient) -> None:
        self.ocr_client = ocr_client

    @staticmethod
    def _extract_pages_sync(
        content_bytes: bytes,
    ) -> list[tuple[int, str, list[bytes]]]:
        try:
            reader = PdfReader(io.BytesIO(content_bytes))
        except Exception as exc:
            raise ProviderError(
                f"Failed to parse PDF document: {redact_text(str(exc))}",
                details={"provider": "pypdf"},
            ) from exc

        pages_data: list[tuple[int, str, list[bytes]]] = []
        pdf_doc: pdfium.PdfDocument | None = None
        try:
            for idx, page in enumerate(reader.pages, start=1):
                raw_text = (page.extract_text() or "").strip()
                page_images: list[bytes] = []
                if not raw_text:
                    try:
                        for img_obj in page.images:
                            if getattr(img_obj, "data", None):
                                page_images.append(bytes(img_obj.data))
                    except Exception:
                        page_images = []
                    if not page_images:
                        try:
                            if pdf_doc is None:
                                pdf_doc = pdfium.PdfDocument(content_bytes)
                            if idx - 1 < len(pdf_doc):
                                pil_img = pdf_doc[idx - 1].render(scale=2.0).to_pil()
                                buf = io.BytesIO()
                                pil_img.convert("RGB").save(buf, format="PNG")
                                page_images.append(buf.getvalue())
                        except Exception:
                            pass
                pages_data.append((idx, raw_text, page_images))
        finally:
            if pdf_doc is not None:
                pdf_doc.close()
        return pages_data

    def _pick_fallback_engines(self, requested: str | None) -> list[str]:
        available = set(self.ocr_client.available_engines())
        order: list[str] = []
        if requested and requested in available and requested != "pypdf":
            order.append(requested)
        for cand in ("rapidocr", "tesseract"):
            if cand in available and cand not in order:
                order.append(cand)
        return order

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        start_perf = time.perf_counter()
        pages_data = await asyncio.to_thread(self._extract_pages_sync, content_bytes)
        extra = profile.get("extra") if isinstance(profile.get("extra"), dict) else {}
        requested_fallback = extra.get("fallback_engine")
        fallback_engines = self._pick_fallback_engines(
            str(requested_fallback) if requested_fallback else None
        )

        blocks: list[OCRBlock] = []
        for page_num, page_text, page_images in pages_data:
            if page_text:
                blocks.append(OCRBlock(text=page_text, confidence=0.99, page=page_num))
                continue
            for img_idx, img_bytes in enumerate(page_images, start=1):
                for fb_engine in fallback_engines:
                    try:
                        fb_profile = {
                            "id": f"pypdf-fb-{fb_engine}",
                            "provider_type": fb_engine,
                            "languages": languages,
                            "model": fb_engine,
                            "timeout_s": profile.get("timeout_s", 60.0),
                        }
                        sub_res = await self.ocr_client.extract(
                            img_bytes,
                            filename=f"{filename}_p{page_num}_img{img_idx}.png",
                            mime_type="image/png",
                            engine=fb_engine,
                            languages=languages,
                            profile=fb_profile,
                            parent_span=parent_span,
                        )
                        for b in sub_res.blocks:
                            if b.text.strip():
                                blocks.append(
                                    OCRBlock(
                                        text=b.text.strip(),
                                        confidence=b.confidence,
                                        page=page_num,
                                    )
                                )
                        break
                    except ProviderError:
                        continue

        full_text = "\n\n".join(b.text for b in blocks if b.text.strip()).strip()
        mean_conf = (
            round(sum(b.confidence for b in blocks) / len(blocks), 4) if blocks else 0.0
        )
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return OCRResult(
            text=full_text,
            blocks=blocks,
            mean_confidence=mean_conf,
            engine=self.name,
            latency_ms=latency_ms,
            char_count=len(full_text),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "pypdf-7")
        try:
            # Verify pypdf & pypdfium2 availability cleanly
            _ = PdfReader
            _ = pdfium.PdfDocument
            return {
                "healthy": True,
                "latency_ms": 0.1,
                "message": "PyPDF + pypdfium2 PDF extraction ready.",
                "model": model,
            }
        except Exception as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": redact_text(str(exc)),
                "model": model,
            }
