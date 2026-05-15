import pytest


@pytest.fixture(autouse=True)
def isolate_baseline_dir(settings, tmp_path):
    settings.BASELINE_DIR = tmp_path / "baselines"
