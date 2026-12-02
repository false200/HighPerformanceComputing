from lattice.coordinator.partition import partition_job


CFG = {
    "workloads": {
        "heat2d": {"grid": 32, "steps": 5, "tiles": 8},
        "batch": {"arrays": 8, "length": 100},
        "mpi_heat": {"grid": 16, "steps": 2},
    }
}


def test_heat_chunks():
    specs = partition_job("heat2d", CFG, 4)
    assert len(specs) == 4
    assert sum(s["rows"] for s in specs) == 32


def test_mpi_single_task():
    specs = partition_job("mpi_heat", CFG, 4)
    assert len(specs) == 1
    assert specs[0]["np"] >= 2
