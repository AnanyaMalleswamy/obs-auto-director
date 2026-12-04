import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity


def prepare_image(img: Image.Image, size=(320, 180)):
    """Convert an image to normalized grayscale pixels."""
    img = img.convert("L")
    img = img.resize(size, Image.Resampling.LANCZOS)
    return np.asarray(img, dtype=np.float32) / 255.0


def mse_distance(img_a: Image.Image, img_b: Image.Image) -> float:
    """Calculate Mean Squared Error between two images."""
    a = prepare_image(img_a)
    b = prepare_image(img_b)
    return float(np.mean((a - b) ** 2))


def ssim_distance(img_a: Image.Image, img_b: Image.Image) -> float:
    """Calculate SSIM-based distance between two images."""
    a = prepare_image(img_a)
    b = prepare_image(img_b)

    score = structural_similarity(a, b, data_range=1.0)
    return float(1.0 - score)