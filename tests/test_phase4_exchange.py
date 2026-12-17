import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from algorithm_benchmark.errors import BenchmarkError
from algorithm_benchmark.exchange import coco_target_summary, read_coco


def test_native_coco_producer_and_cocopp_fixed_target_parity(tmp_path):
    pytest.importorskip("cocoex")
    from importlib.util import find_spec

    if find_spec("cocopp") is None:
        pytest.skip("cocopp optional extra is absent")
    cache = Path(__file__).resolve().parents[1] / ".benchmark" / "cocopp-test-cache"
    cache.mkdir(parents=True, exist_ok=True)
    script = """
import cocoex
import gc
import json
import math
from pathlib import Path
suite = cocoex.Suite("bbob", "instances: 1", "dimensions: 2 function_indices: 1")
observer = cocoex.Observer("bbob", "result_folder: native algorithm_name: sample")
problem = next(iter(suite))
problem.observe_with(observer)
for point in ([2., 2.], [1., 1.], [0., 0.]):
    problem(point)
problem.free()
del problem, observer, suite
gc.collect()
import cocopp
dataset, = cocopp.load("exdata/native")
hits = [None if math.isnan(item[0]) else int(item[0]) for item in dataset.detEvals([2., .1])]
Path("official.json").write_text(json.dumps({"count": int(dataset.maxevals[0]), "hits": hits}))
"""
    complete = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, timeout=45, check=False, capture_output=True, text=True,
        env={**os.environ, "XDG_CACHE_HOME": str(cache), "MPLCONFIGDIR": str(tmp_path / "mpl")},
    )
    assert complete.returncode == 0, complete.stderr
    official = json.loads((tmp_path / "official.json").read_text())
    rows, files = read_coco(tmp_path / "exdata/native")
    row, = rows
    assert row["format"] == "bbob-new2" and row["observed_evaluations"] == official["count"] == 3
    assert len(files) == 2 and row["seed"] is None
    assert coco_target_summary(rows, 2)["first_hits"] == [official["hits"][0]] == [3]
    assert coco_target_summary(rows, .1)["first_hits"] == [official["hits"][1]] == [None]
    assert coco_target_summary(rows, .1)["restart_ert"] is None


def test_legacy_layout_and_explicit_non_target_formats(tmp_path):
    info = tmp_path / "case.info"
    info.write_text("suite = 'bbob', funcId = 1, DIM = 2, Precision = 1e-8, algId = 'legacy'\n% description\ncase.dat, 1:8|0.02\n")
    (tmp_path / "case.dat").write_text("% evaluation | current | best-so-far\n1 5 5 0 0\n4 .02 .02 0 0\n")
    rows, _ = read_coco(tmp_path)
    assert rows[0]["format"] == "bbob-old"
    assert coco_target_summary(rows, .05)["first_hits"] == [4]
    assert coco_target_summary(rows, .01)["first_hits"] == [None]
    info.write_text(info.read_text().replace("suite = 'bbob'", "suite = 'bbob-biobj'"))
    with pytest.raises(BenchmarkError, match="Only standalone scalar"):
        read_coco(tmp_path)


def test_coco_does_not_follow_external_data_paths(tmp_path):
    (tmp_path / "case.info").write_text("funcId = 1, DIM = 2, algId = 'x'\n% comment\n../outside.dat, 1:2|0\n")
    with pytest.raises(BenchmarkError, match="relative COCO"):
        read_coco(tmp_path)
