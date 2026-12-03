"""Heavy ML shard for demos — spikes CPU and RAM (GPU if torch+CUDA is installed).

Workers call: train_shard(header, rows, params) -> dict
Params (optional): epochs, lr, expand (feature blow-up), mem_mb, prefer_gpu
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Sequence, Tuple


def _parse(
    header: Sequence[str], rows: Sequence[str], label_col: str
) -> Tuple[List[List[float]], List[float]]:
    idx = {name: i for i, name in enumerate(header)}
    if label_col not in idx:
        label_col = header[-1]
    y_i = idx[label_col]
    x_idx = [i for i, name in enumerate(header) if name != label_col]
    X: List[List[float]] = []
    y: List[float] = []
    for line in rows:
        parts = line.split(",")
        if len(parts) < len(header):
            continue
        X.append([float(parts[j]) for j in x_idx])
        y.append(float(parts[y_i]))
    return X, y


def _expand(X: List[List[float]], factor: int) -> List[List[float]]:
    """Polynomial / interaction blow-up so matrices get large enough to stress RAM/CPU."""
    factor = max(1, min(int(factor), 64))
    out: List[List[float]] = []
    for row in X:
        feat = list(row)
        # powers
        for p in range(2, min(5, factor + 1)):
            feat.extend([v**p for v in row])
        # pairwise products (capped)
        n = len(row)
        added = 0
        for i in range(n):
            for j in range(i, n):
                feat.append(row[i] * row[j])
                added += 1
                if added >= factor * n:
                    break
            if added >= factor * n:
                break
        # pad / tile to inflate width
        while len(feat) < max(32, factor * max(1, n) * 4):
            feat.extend(feat[: max(1, n)])
        out.append(feat[: max(32, factor * max(1, n) * 4)])
    return out


def _train_torch(X, y, epochs: int, lr: float, prefer_gpu: bool) -> Dict[str, Any]:
    import torch

    device = torch.device("cuda" if prefer_gpu and torch.cuda.is_available() else "cpu")
    xt = torch.tensor(X, dtype=torch.float32, device=device)
    yt = torch.tensor(y, dtype=torch.float32, device=device).unsqueeze(1)
    # fat hidden layers so GPU/CPU + memory climb
    n_in = xt.shape[1]
    model = torch.nn.Sequential(
        torch.nn.Linear(n_in, 512),
        torch.nn.ReLU(),
        torch.nn.Linear(512, 256),
        torch.nn.ReLU(),
        torch.nn.Linear(256, 1),
        torch.nn.Sigmoid(),
    ).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = torch.nn.BCELoss()
    last = 0.0
    t0 = time.time()
    for _ in range(epochs):
        opt.zero_grad()
        pred = model(xt)
        loss = loss_fn(pred, yt)
        loss.backward()
        opt.step()
        last = float(loss.item())
    # touch GPU mem if present
    peak_mem = 0.0
    if device.type == "cuda":
        peak_mem = float(torch.cuda.max_memory_allocated(device)) / (1024 * 1024)
    return {
        "backend": f"torch-{device.type}",
        "loss": last,
        "elapsed_ms": (time.time() - t0) * 1000.0,
        "gpu_mem_mb": peak_mem,
        "n_features": n_in,
        "n_rows": len(X),
        "epochs": epochs,
    }


def _train_numpy(X, y, epochs: int, lr: float, mem_mb: int) -> Dict[str, Any]:
    import array

    t0 = time.time()
    n = len(X)
    d = len(X[0]) if X else 1
    # Scratch arena to push RAM (released when shard ends)
    arena_floats = max(1, int(mem_mb) * 1024 * 1024 // 8)
    scratch = array.array("d", [0.0]) * min(arena_floats, 8_000_000)

    w = [0.0] * d
    b = 0.0
    last_loss = 0.0
    acc = 0.0
    for ep in range(max(1, epochs)):
        loss = 0.0
        correct = 0
        for i, (row, label) in enumerate(zip(X, y)):
            z = b + sum(wj * xj for wj, xj in zip(w, row))
            # saturate
            if z > 30:
                p = 1.0
            elif z < -30:
                p = 0.0
            else:
                p = 1.0 / (1.0 + math.exp(-z))
            err = p - label
            loss += -(
                label * math.log(max(p, 1e-9)) + (1 - label) * math.log(max(1 - p, 1e-9))
            )
            for j in range(d):
                w[j] -= lr * err * row[j]
            b -= lr * err
            if (1.0 if p >= 0.5 else 0.0) == label:
                correct += 1
            # churn scratch so RSS stays hot
            if scratch:
                scratch[i % len(scratch)] = p + err
        last_loss = loss / max(1, n)
        acc = correct / max(1, n)
        # dense mat-vec burn each epoch
        for j in range(d):
            s = 0.0
            for row in X:
                s += row[j % len(row)]
            w[j] += 1e-8 * s
    return {
        "backend": "numpy-sgd",
        "loss": last_loss,
        "accuracy": acc,
        "elapsed_ms": (time.time() - t0) * 1000.0,
        "gpu_mem_mb": 0.0,
        "n_features": d,
        "n_rows": n,
        "epochs": epochs,
        "scratch_mb": min(arena_floats, 8_000_000) * 8 / (1024 * 1024),
        "weights_head": w[:8],
        "bias": b,
    }


def train_shard(header: List[str], rows: List[str], params: Dict[str, Any]) -> Dict[str, Any]:
    label_col = str(params.get("label_col") or (header[-1] if header else "label"))
    epochs = int(params.get("epochs") or 200)
    lr = float(params.get("lr") or 0.05)
    expand = int(params.get("expand") or 24)
    mem_mb = int(params.get("mem_mb") or 512)
    prefer_gpu = str(params.get("prefer_gpu") or "1") not in ("0", "false", "False")
    # Keep the shard busy at least this long so Topology traffic stays visible
    min_seconds = float(params.get("duration_sec") or params.get("min_seconds") or 90.0)
    min_seconds = max(15.0, min(min_seconds, 600.0))

    X, y = _parse(header, rows, label_col)
    if not X:
        X = [[float((i * 3 + k) % 17) for k in range(8)] for i in range(64)]
        y = [float(i % 2) for i in range(64)]
    X = _expand(X, expand)

    t_deadline = time.time() + min_seconds
    rounds = 0
    out: Dict[str, Any] = {}
    while True:
        rounds += 1
        try:
            if prefer_gpu:
                out = _train_torch(X, y, epochs, lr, prefer_gpu=True)
            else:
                raise RuntimeError("cpu path")
        except Exception:
            out = _train_numpy(X, y, epochs, lr, mem_mb)
        if time.time() >= t_deadline:
            break
        # more epochs next pass if we finished early
        epochs = max(epochs, 80)

    out["kernel"] = "ml_load"
    out["pid"] = os.getpid()
    out["rounds"] = rounds
    out["min_seconds"] = min_seconds
    out["elapsed_ms"] = max(float(out.get("elapsed_ms") or 0), (min_seconds) * 1000.0)
    return out
