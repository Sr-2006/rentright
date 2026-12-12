"""Clean up phone photos before OCR: grayscale, crop dark borders, deskew, threshold."""
import cv2
import numpy as np
from PIL import Image


def to_gray(img: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2GRAY)


def crop_borders(gray: np.ndarray) -> tuple[np.ndarray, tuple[int, int]]:
    """Crop the dark background around a photographed page. Returns (crop, (x0, y0))."""
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return gray, (0, 0)
    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
    if w * h < 0.5 * gray.shape[0] * gray.shape[1]:
        return gray, (0, 0)  # no clear page edge; keep everything
    return gray[y:y + h, x:x + w], (x, y)


def skew_angle(gray: np.ndarray) -> float:
    inv = cv2.bitwise_not(gray)
    _, bw = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(bw > 0))
    if len(coords) < 500:
        return 0.0
    angle = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))[-1]
    if angle > 45:
        angle -= 90
    if angle < -45:
        angle += 90
    return float(angle)


def deskew(gray: np.ndarray) -> tuple[np.ndarray, float]:
    angle = skew_angle(gray)
    if abs(angle) < 0.3 or abs(angle) > 15:
        return gray, 0.0
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE), angle


def binarise(gray: np.ndarray) -> np.ndarray:
    den = cv2.fastNlMeansDenoising(gray, h=10)
    return cv2.adaptiveThreshold(den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)


def blur_score(gray: np.ndarray) -> float:
    """Variance of the Laplacian: low means blurry."""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())
