"""OCR extraction module (local RapidOCR/PyPDF/Tesseract + Cloud Vision/HTTP + bridges)."""

from app.ocr.providers import PyPDFOCRProvider, RapidOCRProvider, TesseractOCRProvider
from app.ocr.service import OCRService

__all__ = [
    "OCRService",
    "PyPDFOCRProvider",
    "RapidOCRProvider",
    "TesseractOCRProvider",
]
