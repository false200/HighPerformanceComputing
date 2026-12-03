"""Aggressive ML shard — spike Task Manager CPU / RAM / GPU for demos.

Entrypoint: train_shard / run_shard(header, rows, params)
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Sequence, Tuple


def _parse(header: Sequence[str], rows: Sequence[str], label_col: str) -> Tuple[List[List[float]], List[float]]:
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


def _blow_up(X: List[List[float]], width: int, copies: int) -> List[List[float]]:
    width = max(64, min(int(width), 4096))
    copies = max(1, min(int(copies), 200))
    base = X or [[float(i % 7) for i in range(8)] for _ in range(32)]
    tall: List[List[float]] = []
    for c in range(copies):
        for row in base:
            feat: List[float] = []
            while len(feat) < width:
                for j, v in enumerate(row):
                    feat.append(v * (1.0 + 0.01 * ((c + j) % 9)))
                    feat.append(math.sin(v + 0.1 * c))
                    if len(feat) >= width:
                        break
            tall.append(feat[:width])
    return tall


def _try_torch(X, y, epochs, lr, min_seconds):
    try:
        import torch
    except Exception:
        return None
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    while len(y) < len(X):
        y = y + y
    y = y[: len(X)]
    xt = torch.tensor(X, dtype=torch.float32, device=device)
    yt = torch.tensor(y, dtype=torch.float32, device=device).unsqueeze(1)
    n_in = xt.shape[1]
    model = torch.nn.Sequential(
        torch.nn.Linear(n_in, 2048), torch.nn.ReLU(),
        torch.nn.Linear(2048, 2048), torch.nn.ReLU(),
        torch.nn.Linear(2048, 1024), torch.nn.ReLU(),
        torch.nn.Linear(1024, 1), torch.nn.Sigmoid(),
    ).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = torch.nn.BCELoss()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    t0 = time.time()
    last = 0.0
    ep = 0
    while ep < epochs or (time.time() - t0) < min_seconds:
        opt.zero_grad(set_to_none=True)
        pred = model(xt)
        loss = loss_fn(pred, yt)
        loss.backward()
        opt.step()
        last = float(loss.detach().item())
        junk = xt @ torch.randn(n_in, 512, device=device, dtype=xt.dtype)
        _ = junk.sum()
        ep += 1
    gpu_mem = 0.0
    if device.type == "cuda":
        gpu_mem = float(torch.cuda.max_memory_allocated(device)) / (1024 * 1024)
        torch.cuda.empty_cache()
    return {
        "backend": f"torch-{device.type}", "loss": last,
        "elapsed_ms": (time.time() - t0) * 1000.0, "gpu_mem_mb": gpu_mem,
        "n_features": n_in, "n_rows": len(X), "epochs_ran": ep, "device": str(device),
    }


def _numpy_burn(X, y, epochs, lr, mem_mb, min_seconds):
    t0 = time.time()
    n = len(X)
    d = len(X[0]) if X else 1
    while len(y) < n:
        y = y + y
    y = y[:n]
    floats = max(1, min(int(mem_mb), 1536) * 1024 * 1024 // 8)
    scratch = [0.0] * min(floats, 40_000_000)
    w = [0.0] * d
    b = 0.0
    last_loss = 0.0
    ep = 0
    while ep < epochs or (time.time() - t0) < min_seconds:
        loss = 0.0
        for i, (row, label) in enumerate(zip(X, y)):
            z = b + sum(wj * xj for wj, xj in zip(w, row))
            if z > 30: p = 1.0
            elif z < -30: p = 0.0
            else: p = 1.0 / (1.0 + math.exp(-z))
            err = p - label
            loss += err * err
            for j in range(d):
                w[j] -= lr * err * row[j]
            b -= lr * err
            scratch[i % len(scratch)] = p
            if i % 17 == 0:
                scratch[(i * 13) % len(scratch)] += err
        for j in range(0, d, 3):
            s = 0.0
            for row in X:
                s += row[j]
            w[j] += 1e-9 * s
        last_loss = loss / max(1, n)
        ep += 1
    return {
        "backend": "numpy-sgd-heavy", "loss": last_loss,
        "elapsed_ms": (time.time() - t0) * 1000.0, "gpu_mem_mb": 0.0,
        "n_features": d, "n_rows": n, "epochs_ran": ep,
        "scratch_mb": (len(scratch) * 8) / (1024 * 1024), "device": "cpu",
    }


def train_shard(header: List[str], rows: List[str], params: Dict[str, Any]) -> Dict[str, Any]:
    label_col = str(params.get("label_col") or (header[-1] if header else "label"))
    epochs = int(params.get("epochs") or 500)
    lr = float(params.get("lr") or 0.02)
    expand = int(params.get("expand") or 64)
    mem_mb = int(params.get("mem_mb") or 1024)
    prefer_gpu = str(params.get("prefer_gpu") or "1") not in ("0", "false", "False")
    min_seconds = float(params.get("min_seconds") or params.get("duration_sec") or 60.0)
    copies = int(params.get("copies") or 50)
    X0, y0 = _parse(header, rows, label_col)
    X = _blow_up(X0, width=max(128, expand * 8), copies=copies)
    out = _try_torch(X, list(y0), epochs, lr, min_seconds) if prefer_gpu else None
    if out is None:
        out = _numpy_burn(X, list(y0), epochs, lr, mem_mb, min_seconds)
    out["kernel"] = "ml_load"
    out["pid"] = os.getpid()
    out["min_seconds_target"] = min_seconds
    return out


run_shard = train_shard
