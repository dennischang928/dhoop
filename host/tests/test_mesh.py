import math

import numpy as np
import pytest

from dhoop_host.mesh import (box_mesh, default_mesh_path, display_matrix, euler_zyx, load_obj,
                             mount_matrix, to_gl4x4)


def test_load_real_housing_obj():
    path = default_mesh_path()
    if not path.exists():
        pytest.skip("iphone-app/Resources/housing.obj not present")
    v, f = load_obj(path)
    assert f.shape == (40000, 3)
    size = v.max(0) - v.min(0)
    assert size == pytest.approx([41.0, 13.7, 46.1], abs=0.2)
    assert np.abs((v.max(0) + v.min(0)) / 2).max() < 1.0  # centred
    assert np.argmin(size) == 1  # Y is the thin axis


def test_obj_quads_slashes_negative_indices(tmp_path):
    p = tmp_path / "q.obj"
    p.write_text("# quad\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvn 0 0 1\nf 1/1/1 2/2/1 3/3/1 4/4/1\nf -4 -3 -2\n")
    v, f = load_obj(p)
    assert v.shape == (4, 3)
    assert f.tolist() == [[0, 1, 2], [0, 2, 3], [0, 1, 2]]


def test_obj_bad_index(tmp_path):
    p = tmp_path / "bad.obj"
    p.write_text("v 0 0 0\nf 1 2 3\n")
    with pytest.raises(ValueError):
        load_obj(p)


def test_box_fallback():
    v, f = box_mesh()
    assert v.shape == (8, 3) and f.shape == (12, 3)


@pytest.mark.parametrize("ypr", [(0, 0, 0), (30, -20, 45), (-170, 80, -120), (90, 10, 5)])
def test_rotation_is_proper_and_matches_firmware_accel_formula(ypr):
    r = euler_zyx(*ypr)
    assert np.allclose(r @ r.T, np.eye(3)) and math.isclose(np.linalg.det(r), 1.0)
    yaw, pitch, roll = ypr
    a = r.T @ np.array([0, 0, 1.0])  # gravity seen by the IMU (reads +1 g up when flat)
    roll_acc = math.degrees(math.atan2(a[1], a[2]))
    pitch_acc = math.degrees(math.atan2(-a[0], math.hypot(a[1], a[2])))
    assert roll_acc == pytest.approx(roll, abs=1e-6)
    assert pitch_acc == pytest.approx(pitch, abs=1e-6)


def test_yaw_is_counter_clockwise_about_up():
    x = euler_zyx(90, 0, 0) @ np.array([1.0, 0, 0])
    assert np.allclose(x, [0, 1, 0])


def test_default_mount_puts_thin_axis_up():
    m = mount_matrix(90, 0, 0)
    assert np.allclose(m @ [0, 1, 0], [0, 0, 1])
    for rx in (0, 90, 180, 270):
        for ry in (0, 90, 180, 270):
            for rz in (0, 90, 180, 270):
                mm = mount_matrix(rx, ry, rz)
                assert set(np.abs(mm).flatten()) <= {0.0, 1.0}
                assert np.allclose(mm @ mm.T, np.eye(3))


def test_neutral_makes_current_pose_the_reference():
    m = mount_matrix(90, 0, 0)
    n = euler_zyx(40, -15, 20)
    assert np.allclose(display_matrix(40, -15, 20, m, n), m)
    assert np.allclose(display_matrix(0, 0, 0, m, None), m)


def test_gl_matrix_layout():
    vals = to_gl4x4(euler_zyx(90, 0, 0))
    assert len(vals) == 16 and vals[15] == 1.0 and vals[3] == 0.0
    assert vals[1] == pytest.approx(-1.0)  # row-major: row 0 = [cos, -sin, 0, 0]
