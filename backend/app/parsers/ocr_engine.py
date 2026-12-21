"""OCR runtime detection, image preprocessing, and Tesseract page extraction."""

from dataclasses import dataclass
import shutil
import subprocess

from PIL import Image, ImageFilter, ImageOps
import pytesseract
from pytesseract import Output

from app.core.config import Settings
from app.schemas.common import DependencyStatus


@dataclass(frozen=True)
class OCRPageResult:
    """Extracted text and confidence metrics for a single OCR-processed page."""

    available: bool
    text: str
    mean_confidence: float | None  # 0.0 to 100.0
    word_count: int
    needs_manual_verification: bool
    warning: str | None = None


def _resolve_tesseract_executable(settings: Settings) -> str | None:
    return settings.tesseract_cmd.strip() or shutil.which("tesseract")


def check_tesseract_availability(settings: Settings) -> DependencyStatus:
    """Inspect whether the external Tesseract OCR binary is installed and callable."""
    executable = _resolve_tesseract_executable(settings)
    if not executable:
        return DependencyStatus(
            name="tesseract-ocr",
            available=False,
            version=None,
            note="External Tesseract OCR binary not found on PATH. Install it to enable scanned PDF extraction.",
        )

    try:
        completed = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode == 0:
            first_line = (completed.stdout or completed.stderr).splitlines()[0].strip()
            return DependencyStatus(
                name="tesseract-ocr",
                available=True,
                version=first_line,
                note=f"Detected at {executable}",
            )
        return DependencyStatus(
            name="tesseract-ocr",
            available=False,
            version=None,
            note=f"Executable '{executable}' returned exit code {completed.returncode}.",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return DependencyStatus(
            name="tesseract-ocr",
            available=False,
            version=None,
            note=f"Failed to probe Tesseract binary: {exc.__class__.__name__}",
        )


def preprocess_image_for_ocr(image: Image.Image) -> Image.Image:
    """Apply lightweight preprocessing to improve Tesseract accuracy on scanned statements."""
    gray = ImageOps.grayscale(image)
    contrasted = ImageOps.autocontrast(gray, cutoff=1)
    sharpened = contrasted.filter(ImageFilter.SHARPEN)
    return sharpened


def run_ocr_on_image(
    image: Image.Image,
    settings: Settings,
    *,
    confidence_threshold: float = 75.0,
) -> OCRPageResult:
    """Run Tesseract OCR on a PIL image and capture per-page confidence."""
    executable = _resolve_tesseract_executable(settings)
    if not executable:
        return OCRPageResult(
            available=False,
            text="",
            mean_confidence=None,
            word_count=0,
            needs_manual_verification=True,
            warning=(
                "Tesseract OCR binary is not installed or not on PATH. "
                "Install Tesseract OCR and optionally configure TESSERACT_CMD to extract scanned pages."
            ),
        )

    pytesseract.pytesseract.tesseract_cmd = executable
    processed = preprocess_image_for_ocr(image)

    try:
        data = pytesseract.image_to_data(
            processed,
            lang=settings.ocr_language,
            output_type=Output.DICT,
            config="--oem 3 --psm 6",
        )
    except Exception as exc:
        return OCRPageResult(
            available=False,
            text="",
            mean_confidence=None,
            word_count=0,
            needs_manual_verification=True,
            warning=f"OCR execution failed: {exc.__class__.__name__}.",
        )

    # Reconstruct lines preserving visual reading order
    lines: dict[tuple[int, int, int], list[str]] = {}
    confidences: list[float] = []
    texts = data.get("text", [])
    confs = data.get("conf", [])
    block_nums = data.get("block_num", [])
    par_nums = data.get("par_num", [])
    line_nums = data.get("line_num", [])

    for idx, word in enumerate(texts):
        cleaned = (word or "").strip()
        if not cleaned:
            continue
        key = (
            int(block_nums[idx]) if idx < len(block_nums) else 0,
            int(par_nums[idx]) if idx < len(par_nums) else 0,
            int(line_nums[idx]) if idx < len(line_nums) else 0,
        )
        lines.setdefault(key, []).append(cleaned)
        if idx < len(confs):
            try:
                conf_val = float(confs[idx])
                if conf_val >= 0:
                    confidences.append(conf_val)
            except (ValueError, TypeError):
                pass

    ordered_lines = [" ".join(words) for _, words in sorted(lines.items())]
    extracted_text = "\n".join(ordered_lines).strip()
    mean_conf = round(sum(confidences) / len(confidences), 2) if confidences else None
    needs_review = mean_conf is None or mean_conf < confidence_threshold or not extracted_text

    warning: str | None = None
    if not extracted_text:
        warning = "OCR produced no readable text on this page; manual verification required."
    elif mean_conf is not None and mean_conf < confidence_threshold:
        warning = (
            f"OCR confidence ({mean_conf:.1f}%) is below threshold ({confidence_threshold:.0f}%); "
            "verify extracted values manually."
        )

    return OCRPageResult(
        available=True,
        text=extracted_text,
        mean_confidence=mean_conf,
        word_count=len(confidences),
        needs_manual_verification=needs_review,
        warning=warning,
    )
