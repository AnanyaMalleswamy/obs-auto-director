from obsdirector.vision import dhash, hamming
from PIL import Image, ImageDraw

from experiments.metrics import (
    prepare_image,
    mse_distance,
    ssim_distance,
)


def create_test_images():
    image_a = Image.new("RGB", (320, 180), "white")

    image_b = Image.new("RGB", (320, 180), "white")
    draw = ImageDraw.Draw(image_b)
    draw.rectangle((50, 40, 250, 140), fill="black")

    return image_a, image_b


def test_identical_images():
    image_a, _ = create_test_images()

    assert mse_distance(image_a, image_a) == 0.0
    assert abs(ssim_distance(image_a, image_a)) < 0.0001


def test_different_images():
    image_a, image_b = create_test_images()

    assert mse_distance(image_a, image_b) > 0
    assert ssim_distance(image_a, image_b) > 0


def test_dhash_detects_different_images():
    image_a, image_b = create_test_images()

    hash_a = dhash(image_a)
    hash_b = dhash(image_b)

    assert hamming(hash_a, hash_b) > 0


def test_mse_is_symmetric():
    image_a, image_b = create_test_images()

    assert mse_distance(image_a, image_b) == mse_distance(image_b, image_a)


def test_ssim_is_symmetric():
    image_a, image_b = create_test_images()

    assert abs(
        ssim_distance(image_a, image_b)
        - ssim_distance(image_b, image_a)
    ) < 0.0001
