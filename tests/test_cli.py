from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_check(path):
    return subprocess.run(
        [sys.executable, "-m", "catalogiq", str(path)],
        capture_output=True, text=True, timeout=10,
    )


def test_demo():
    result = run_check(ROOT / "examples" / "sample.json")
    assert result.returncode == 0
    assert "3 products across 2 catalogues" in result.stdout
    assert "With price: 2 | Unknown price: 1" in result.stdout


@pytest.mark.parametrize("value", ["[]", "{", '[{"name":"Example"}]'])
def test_invalid_input_leaves_file_unchanged(tmp_path, value):
    path = tmp_path / "input.json"
    path.write_text(value)
    result = run_check(path)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert path.read_text() == value
