FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    g++ python3 python3-pip libgomp1 openmpi-bin libopenmpi-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/lattice
COPY requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt
COPY . .

RUN mkdir -p bin \
 && g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels \
 && mpic++ -O2 -std=c++17 -Wall native/mpi_kernels.cpp -o bin/mpi_kernels \
 && chmod +x bin/omp_kernels bin/mpi_kernels

ENV PYTHONPATH=/opt/lattice
ENV LATTICE_OMP_KERNELS=/opt/lattice/bin/omp_kernels
ENV LATTICE_MPI_KERNELS=/opt/lattice/bin/mpi_kernels

COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["coordinator"]
