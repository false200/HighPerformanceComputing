from lattice.worker.runners import run_omp


def test_omp_fallback_heat():
    out = run_omp("heat2d", {"grid": 16, "steps": 3, "start_row": 0, "rows": 16})
    assert out["kernel"] == "heat2d"
    assert "checksum" in out
