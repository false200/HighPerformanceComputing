/**
 * MPI kernels for Lattice cloud pool (tightly coupled).
 * Modes: mpi_heat | mpi_matmul
 */
#include <mpi.h>
#include <cmath>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

struct Args {
  std::string mode = "mpi_heat";
  int grid = 64;
  int steps = 20;
  int n = 256;
};

static int parse_int(const char* s, int fb) {
  return s ? static_cast<int>(std::strtol(s, nullptr, 10)) : fb;
}

static Args parse_args(int argc, char** argv) {
  Args a;
  if (argc >= 2) a.mode = argv[1];
  for (int i = 2; i < argc; ++i) {
    std::string k = argv[i];
    const char* v = (i + 1 < argc) ? argv[i + 1] : nullptr;
    if (k == "--grid" && v) { a.grid = parse_int(v, a.grid); ++i; }
    else if (k == "--steps" && v) { a.steps = parse_int(v, a.steps); ++i; }
    else if (k == "--n" && v) { a.n = parse_int(v, a.n); ++i; }
  }
  return a;
}

static int run_heat(const Args& a, int rank, int world) {
  const int n = a.grid;
  const int rows = n / world;
  const int r0 = rank * rows;
  const int local_rows = (rank == world - 1) ? (n - r0) : rows;
  std::vector<double> u(static_cast<size_t>(local_rows + 2) * n, 0.0);
  std::vector<double> v = u;
  if (rank == 0) {
    for (int j = 0; j < n; ++j) u[j] = 1.0;  // halo row 0 used as top when rank0 owns row0
  }
  for (int step = 0; step < a.steps; ++step) {
    // exchange halos
    MPI_Request reqs[4];
    int nr = 0;
    if (rank > 0) {
      MPI_Irecv(u.data(), n, MPI_DOUBLE, rank - 1, 1, MPI_COMM_WORLD, &reqs[nr++]);
      MPI_Isend(u.data() + n, n, MPI_DOUBLE, rank - 1, 2, MPI_COMM_WORLD, &reqs[nr++]);
    }
    if (rank + 1 < world) {
      MPI_Irecv(u.data() + static_cast<size_t>(local_rows + 1) * n, n, MPI_DOUBLE, rank + 1, 2, MPI_COMM_WORLD, &reqs[nr++]);
      MPI_Isend(u.data() + static_cast<size_t>(local_rows) * n, n, MPI_DOUBLE, rank + 1, 1, MPI_COMM_WORLD, &reqs[nr++]);
    }
    MPI_Waitall(nr, reqs, MPI_STATUSES_IGNORE);
    for (int i = 1; i <= local_rows; ++i) {
      const int gi = r0 + i - 1;
      if (gi == 0 || gi == n - 1) continue;
      for (int j = 1; j < n - 1; ++j) {
        const size_t idx = static_cast<size_t>(i) * n + j;
        v[idx] = u[idx] + 0.1 * (u[idx - n] + u[idx + n] + u[idx - 1] + u[idx + 1] - 4.0 * u[idx]);
      }
    }
    u.swap(v);
  }
  double local = 0.0;
  for (int i = 1; i <= local_rows; ++i)
    for (int j = 0; j < n; ++j)
      local += u[static_cast<size_t>(i) * n + j];
  double checksum = 0.0;
  MPI_Reduce(&local, &checksum, 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
  if (rank == 0) {
    std::cout << std::setprecision(17)
              << "{\"kernel\":\"mpi_heat\",\"checksum\":" << checksum
              << ",\"grid\":" << n << ",\"steps\":" << a.steps
              << ",\"np\":" << world << "}\n";
  }
  return 0;
}

static int run_matmul(const Args& a, int rank, int world) {
  const int n = a.n;
  const int rows = n / world;
  const int r0 = rank * rows;
  const int local_rows = (rank == world - 1) ? (n - r0) : rows;
  std::vector<double> A(static_cast<size_t>(local_rows) * n);
  std::vector<double> B(static_cast<size_t>(n) * n);
  std::vector<double> C(static_cast<size_t>(local_rows) * n, 0.0);
  for (int i = 0; i < local_rows; ++i)
    for (int j = 0; j < n; ++j)
      A[static_cast<size_t>(i) * n + j] = 0.001 * ((r0 + i + 1) * (j + 1));
  if (rank == 0) {
    for (int i = 0; i < n; ++i)
      for (int j = 0; j < n; ++j)
        B[static_cast<size_t>(i) * n + j] = 0.001 * ((i + 1) + (j + 1));
  }
  MPI_Bcast(B.data(), n * n, MPI_DOUBLE, 0, MPI_COMM_WORLD);
  for (int i = 0; i < local_rows; ++i)
    for (int k = 0; k < n; ++k)
      for (int j = 0; j < n; ++j)
        C[static_cast<size_t>(i) * n + j] += A[static_cast<size_t>(i) * n + k] * B[static_cast<size_t>(k) * n + j];
  double local = 0.0;
  for (double x : C) local += x;
  double checksum = 0.0;
  MPI_Reduce(&local, &checksum, 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
  if (rank == 0) {
    std::cout << std::setprecision(17)
              << "{\"kernel\":\"mpi_matmul\",\"checksum\":" << checksum
              << ",\"n\":" << n << ",\"np\":" << world << "}\n";
  }
  return 0;
}

int main(int argc, char** argv) {
  MPI_Init(&argc, &argv);
  int rank = 0, world = 1;
  MPI_Comm_rank(MPI_COMM_WORLD, &rank);
  MPI_Comm_size(MPI_COMM_WORLD, &world);
  Args a = parse_args(argc, argv);
  int rc = 1;
  if (a.mode == "mpi_heat") rc = run_heat(a, rank, world);
  else if (a.mode == "mpi_matmul") rc = run_matmul(a, rank, world);
  else if (rank == 0) std::cerr << "unknown mode\n";
  MPI_Finalize();
  return rc;
}
