"""OCR runtime detection, image preprocessing, Tesseract + RapidOCR ONNX extraction."""

from dataclasses import dataclass
import importlib.metadata
import shutil
import subprocess
import threading
from typing import Any

from PIL import Image, ImageFilter, ImageOps
import pytesseract
from pytesseract import Output

from app.core.config import Settings
from app.schemas.common import DependencyStatus

_rapidocr_lock = threading.Lock()
_rapidocr_engine: Any | None = None
_rapidocr_init_failed = False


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


def _get_rapidocr_engine() -> Any | None:
    """Lazily initialize the pure-Python RapidOCR (ONNX) engine once per process."""
    global _rapidocr_engine, _rapidocr_init_failed
    if _rapidocr_engine is not None:
        return _rapidocr_engine
    if _rapidocr_init_failed:
        return None
    with _rapidocr_lock:
        if _rapidocr_engine is not None:
            return _rapidocr_engine
        if _rapidocr_init_failed:
            return None
        try:
            from rapidocr import RapidOCR

            _rapidocr_engine = RapidOCR()
            return _rapidocr_engine
        except Exception:
            _rapidocr_init_failed = True
            return None


def _rapidocr_version() -> str | None:
    try:
        return importlib.metadata.version("rapidocr")
    except importlib.metadata.PackageNotFoundError:
        return None


def check_tesseract_availability(settings: Settings) -> DependencyStatus:
    """Inspect whether Tesseract OCR or serverless RapidOCR (ONNX) fallback is available."""
    executable = _resolve_tesseract_executable(settings)
    if executable:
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
        except (OSError, subprocess.SubprocessError):
            pass

    rapid_ver = _rapidocr_version()
    if rapid_ver is not None:
        return DependencyStatus(
            name="tesseract-ocr",
            available=True,
            version=f"RapidOCR {rapid_ver} (ONNX)",
            note="External Tesseract binary not present; using serverless RapidOCR (ONNX) fallback.",
        )

    return DependencyStatus(
        name="tesseract-ocr",
        available=False,
        version=None,
        note="Neither Tesseract OCR binary nor RapidOCR is available.",
    )


def preprocess_image_for_ocr(image: Image.Image) -> Image.Image:
    """Apply lightweight preprocessing to improve OCR accuracy on scanned statements."""
    gray = ImageOps.grayscale(image)
    contrasted = ImageOps.autocontrast(gray, cutoff=1)
    sharpened = contrasted.filter(ImageFilter.SHARPEN)
    return sharpened


def _reconstruct_rapidocr_lines(boxes: Any, txts: Any) -> str:
    """Group RapidOCR text detections into visual top-to-bottom, left-to-right lines."""
    if not txts:
        return ""
    items: list[tuple[float, float, float, str]] = []
    for idx, txt in enumerate(txts):
        cleaned = str(txt or "").strip()
        if not cleaned:
            continue
        if boxes is not None and idx < len(boxes):
            pts = boxes[idx]
            ys = [float(p[1]) for p in pts]
            xs = [float(p[0]) for p in pts]
            y_mid = (min(ys) + max(ys)) / 2.0
            height = max(8.0, max(ys) - min(ys))
            x_min = min(xs)
        else:
            y_mid = float(idx * 20)
            height = 16.0
            x_min = 0.0
        items.append((y_mid, x_min, height, cleaned))

    if not items:
        return ""

    items.sort(key=lambda item: (item[0], item[1]))
    lines: list[list[tuple[float, float, float, str]]] = []
    for item in items:
        if not lines:
            lines.append([item])
            continue
        prev_y = sum(x[0] for x in lines[-1]) / len(lines[-1])
        tol = max(10.0, max(x[2] for x in lines[-1]) * 0.6)
        if abs(item[0] - prev_y) <= tol:
            lines[-1].append(item)
        else:
            lines.append([item])

    rendered = []
    for line in lines:
        line.sort(key=lambda x: x[1])
        rendered.append(" ".join(x[3] for x in line))
    return "\n".join(rendered).strip()


def _run_rapidocr_on_image(
    image: Image.Image,
    *,
    confidence_threshold: float,
) -> OCRPageResult:
    """Execute pure-Python RapidOCR (ONNX) fallback on a PIL image."""
    engine = _get_rapidocr_engine()
    if engine is None:
        return OCRPageResult(
            available=False,
            text="",
            mean_confidence=None,
            word_count=0,
            needs_manual_verification=True,
            warning=(
                "OCR runtime is unavailable (neither Tesseract binary nor RapidOCR could initialize)."
            ),
        )

    try:
        import numpy as np

        rgb_img = image.convert("RGB")
        res = engine(np.array(rgb_img))
    except Exception as exc:
        return OCRPageResult(
            available=False,
            text="",
            mean_confidence=None,
            word_count=0,
            needs_manual_verification=True,
            warning=f"Serverless OCR execution failed: {exc.__class__.__name__}.",
        )

    txts = getattr(res, "txts", None) or ()
    scores = getattr(res, "scores", None) or ()
    boxes = getattr(res, "boxes", None)

    extracted_text = _reconstruct_rapidocr_lines(boxes, txts)
    valid_scores = [float(s) * 100.0 for s in scores if s is not None]
    mean_conf = round(sum(valid_scores) / len(valid_scores), 2) if valid_scores else None
    word_count = sum(len(str(t).split()) for t in txts if str(t).strip())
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
        word_count=word_count,
        needs_manual_verification=needs_review,
        warning=warning,
    )


def run_ocr_on_image(
    image: Image.Image,
    settings: Settings,
    *,
    confidence_threshold: float = 75.0,
) -> OCRPageResult:
    """Run Tesseract OCR on a PIL image, falling back to RapidOCR (ONNX) when unavailable."""
    executable = _resolve_tesseract_executable(settings)
    if not executable:
        return _run_rapidocr_on_image(image, confidence_threshold=confidence_threshold)

    pytesseract.pytesseract.tesseract_cmd = executable
    processed = preprocess_image_for_ocr(image)

    try:
        data = pytesseract.image_to_data(
            processed,
            lang=settings.ocr_language,
            output_type=Output.DICT,
            config="--oem 3 --psm 6",
        )
    except Exception:
        return _run_rapidocr_on_image(image, confidence_threshold=confidence_threshold)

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
