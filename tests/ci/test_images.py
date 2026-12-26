"""Check what the hosted services are built from."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_images_are_pinned_and_agree() -> None:
    files = sorted((ROOT / "infrastructure").glob("*.Dockerfile"))
    assert len(files) == 2
    images = {
        image
        for file in files
        for image in re.findall(r"^FROM (\S+)", file.read_text(), re.MULTILINE)
    }
    # A tag can move to other content, a digest can't.
    assert all(re.search(r":[\d.]+(-\w+)?@sha256:[0-9a-f]{64}$", i) for i in images)
    # Every file has the same version of both.
    assert len(images) == 2
    [python] = (image for image in images if image.startswith("python:"))
    wanted = (ROOT / ".python-version").read_text().strip()
    assert python.startswith(f"python:{wanted}.")
