"""Salta gauge configuration reader. Coordinates use EXIF-transposed pixels."""
from .reader import analyze_image, ImageInputError

__version__ = "0.0.3"
__all__ = ["analyze_image", "ImageInputError"]
