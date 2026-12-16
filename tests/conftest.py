import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recorder


@pytest.fixture(autouse=True)
def no_live_result_pools():
    """Main-loop tests run on a fake clock: never let the settled-pool read reach the live HKJC endpoint."""
    saved = recorder.read_result_pools
    recorder.read_result_pools = lambda day, venue, n: []
    yield
    recorder.read_result_pools = saved
