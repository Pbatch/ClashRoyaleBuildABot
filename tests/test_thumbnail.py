"""Tests for thumbnail resizing and hex round-tripping."""

import numpy as np

from clashroyalebuildabot.utils.thumbnail import from_hex, thumbnail, to_hex


def test_thumbnail_rgb_and_grey_shapes() -> None:
    image = np.full((32, 48, 3), 120, dtype=np.uint8)
    rgb = thumbnail(image, (16, 6))
    grey = thumbnail(image, (16, 6), grey=True)
    assert rgb.shape == (6, 16, 3)
    assert rgb.dtype == np.uint8
    assert grey.shape == (6, 16)
    assert grey.dtype == np.uint8


def test_hex_roundtrip_rgb_and_grey() -> None:
    rng = np.random.default_rng(0)
    rgb = rng.integers(0, 256, size=(6, 16, 3), dtype=np.uint8)
    assert np.array_equal(from_hex(to_hex(rgb), (16, 6)), rgb)

    grey = rng.integers(0, 256, size=(6, 16), dtype=np.uint8)
    assert np.array_equal(from_hex(to_hex(grey), (16, 6), grey=True), grey)
