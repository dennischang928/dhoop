"""Tiny OBJ loader and the rotation math for the 3D view (numpy only, no Qt).

Frames
  housing  : the CAD mesh's axes (mm; Y is the thin axis)
  IMU/body : the firmware's axes; flat board = Z up. Angles follow the usual
             Z-Y-X (yaw, pitch, roll) convention, which matches the firmware's
             roll = atan2(ay, az), pitch = atan2(-ax, sqrt(ay^2 + az^2)), and yaw
             integrated counter-clockwise about up.
  world    : Z up (pyqtgraph's GL view is Z up too).

  v_world = N^T . R(yaw, pitch, roll) . M . v_housing
    M = mount offset (housing -> IMU), from the 0/90/180/270 selectors
    N = R at the moment "Set as neutral" was pressed (identity by default)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

HOUSING_SIZE_MM = (41.0, 13.7, 46.1)


def default_mesh_path() -> Path:
    # The repo keeps one copy of the housing mesh, inside the iPhone app.
    return Path(__file__).resolve().parents[2] / "iphone-app" / "Resources" / "housing.obj"


def load_obj(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Vertices (N,3 float32) and triangle faces (M,3 int32). Polygons are fanned."""
    verts: list[list[float]] = []
    faces: list[list[int]] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                parts = line.split()
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif line.startswith("f "):
                idx = []
                for tok in line.split()[1:]:
                    i = int(tok.split("/")[0])
                    idx.append(i - 1 if i > 0 else len(verts) + i)  # OBJ is 1-based; negatives are relative
                for k in range(1, len(idx) - 1):
                    faces.append([idx[0], idx[k], idx[k + 1]])
    v = np.asarray(verts, dtype=np.float32).reshape(-1, 3)
    fc = np.asarray(faces, dtype=np.int32).reshape(-1, 3)
    if len(fc) and (fc.max() >= len(v) or fc.min() < 0):
        raise ValueError(f"{path}: face index out of range")
    return v, fc


def box_mesh(size=HOUSING_SIZE_MM) -> tuple[np.ndarray, np.ndarray]:
    """Fallback housing-sized box when the OBJ can't be found."""
    sx, sy, sz = (s / 2 for s in size)
    v = np.array([[x, y, z] for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)], dtype=np.float32)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]], dtype=np.int32)
    return v, f


def rot_x(deg: float) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(deg: float) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(deg: float) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def euler_zyx(yaw: float, pitch: float, roll: float) -> np.ndarray:
    """Body -> world rotation: R = Rz(yaw) . Ry(pitch) . Rx(roll)."""
    return rot_z(yaw) @ rot_y(pitch) @ rot_x(roll)


def mount_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    """Housing -> IMU: rotate about X, then Y, then Z (fixed axes)."""
    m = rot_z(rz) @ rot_y(ry) @ rot_x(rx)
    return np.round(m, 12)  # multiples of 90 deg: keep exact 0/+-1


def display_matrix(yaw: float, pitch: float, roll: float, mount: np.ndarray,
                   neutral: np.ndarray | None = None) -> np.ndarray:
    r = euler_zyx(yaw, pitch, roll)
    if neutral is not None:
        r = neutral.T @ r
    return r @ mount


def to_gl4x4(m3: np.ndarray) -> list[float]:
    """3x3 rotation -> row-major 4x4 list for QMatrix4x4."""
    out = np.eye(4)
    out[:3, :3] = m3
    return [float(x) for x in out.flatten()]
