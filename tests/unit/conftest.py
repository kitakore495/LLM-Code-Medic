from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@pytest.fixture
def scratch():
    with TemporaryDirectory(prefix="medic-unit-") as directory:
        yield Path(directory)
