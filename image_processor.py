"""OpenCV + Pillow image preprocessing and blur detection for OCR accuracy."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


@dataclass
class ProcessedImage:
    """Container for preprocessed OCR image array and quality metrics."""

    ocr_image_path: Path
    width: int
    height: int
    blur_score: float
    is_blurry: bool


class ImageProcessor:
    """Preprocess receipt screenshots and photos to improve OCR quality."""

    def __init__(self, blur_threshold: float = 60.0) -> None:
        self.blur_threshold = blur_threshold

    def measure_blur(self, gray_image: np.ndarray) -> float:
        """Compute Laplacian variance; lower values indicate blurrier images."""
        return float(cv2.Laplacian(gray_image, cv2.CV_64F).var())

    def preprocess_for_ocr(self, input_path: Path | str, output_path: Path | str) -> ProcessedImage:
        """Auto-orient, upscale small receipts, denoise, enhance contrast, and save PNG for OCR."""
        src = Path(input_path)
        dst = Path(output_path)

        # Respect EXIF orientation using Pillow first
        with Image.open(src) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            rgb = np.array(pil_img.convert("RGB"))

        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        blur_score = self.measure_blur(gray)
        is_blurry = blur_score < self.blur_threshold

        # Upscale small receipts to help Tesseract with Myanmar glyphs
        min_width = 1200
        if width < min_width:
            scale = min(2.5, min_width / max(width, 1))
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

        # Contrast enhancement (CLAHE) preserves faint receipt labels
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)

        # Gentle denoising to avoid erasing Myanmar diacritics
        denoised = cv2.fastNlMeansDenoising(enhanced, None, h=10, templateWindowSize=7, searchWindowSize=21)

        # Save preprocessed grayscale PNG
        dst.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(dst), denoised)

        logger.debug(
            "Preprocessed image %dx%d -> blur_score=%.2f (blurry=%s)",
            width,
            height,
            blur_score,
            is_blurry,
        )
        return ProcessedImage(
            ocr_image_path=dst,
            width=width,
            height=height,
            blur_score=blur_score,
            is_blurry=is_blurry,
        )

    @staticmethod
    def get_image_dimensions(image_path: Path | str) -> Tuple[int, int]:
        with Image.open(image_path) as img:
            return img.size
