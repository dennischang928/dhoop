"""Live 3D housing (pyqtgraph.opengl). Falls back to a message if OpenGL or
PyOpenGL isn't available; the rest of the app keeps working."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..mesh import box_mesh, display_matrix, euler_zyx, load_obj, mount_matrix, to_gl4x4

ORANGE = (1.0, 0.52, 0.10, 1.0)


def _register_shader() -> str:
    """Two-sided head-light shading: the decimated CAD mesh has mixed triangle
    winding, and pyqtgraph's 'shaded' lights faces from behind the camera."""
    from pyqtgraph.opengl import shaders

    name = "dhoop_lit"
    if name not in shaders.ShaderProgram.names:
        shaders.ShaderProgram(name, [
            shaders.VertexShader("""
                uniform mat4 u_mvp;
                uniform mat3 u_normal;
                attribute vec4 a_position;
                attribute vec3 a_normal;
                attribute vec4 a_color;
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    v_normal = normalize(u_normal * a_normal);
                    v_color = a_color;
                    gl_Position = u_mvp * a_position;
                }
            """),
            shaders.FragmentShader("""
                #ifdef GL_ES
                precision mediump float;
                #endif
                varying vec4 v_color;
                varying vec3 v_normal;
                void main() {
                    vec3 n = normalize(v_normal);
                    float key = abs(dot(n, normalize(vec3(0.35, 0.55, 1.0))));
                    float fill = abs(dot(n, normalize(vec3(-0.6, -0.2, 0.5))));
                    vec3 rgb = v_color.rgb * (0.28 + 0.62 * key + 0.18 * fill);
                    gl_FragColor = vec4(min(rgb, vec3(1.0)), v_color.a);
                }
            """),
        ])
    return name


class HousingView(QtWidgets.QWidget):
    def __init__(self, mesh_path: Path | None, enable_gl: bool = True, parent=None):
        super().__init__(parent)
        self.mount = mount_matrix(90, 0, 0)
        self.neutral: np.ndarray | None = None
        self.last_ypr = (0.0, 0.0, 0.0)
        self.available = False
        self.message = ""
        self.mesh_info = ""
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._gl = None
        if enable_gl:
            try:
                self._build_gl(mesh_path)
                lay.addWidget(self._gl)
                self.available = True
            except Exception as exc:  # PyOpenGL missing, no GL driver, bad mesh...
                self.message = f"3D view unavailable: {exc}"
        else:
            self.message = "3D view disabled (--no-3d)"
        if not self.available:
            self._show_message(lay)

    def _show_message(self, lay) -> None:
        label = QtWidgets.QLabel(self.message + "\nPlots, logging and replay still work.")
        label.setWordWrap(True)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        label.setMinimumHeight(160)
        label.setStyleSheet("color: palette(mid); border: 1px dashed palette(mid); padding: 12px;")
        lay.addWidget(label)

    def _build_gl(self, mesh_path: Path | None) -> None:
        import pyqtgraph.opengl as gl

        if mesh_path and Path(mesh_path).exists():
            verts, faces = load_obj(mesh_path)
            self.mesh_info = f"{Path(mesh_path).name}: {len(faces):,} triangles"
        else:
            verts, faces = box_mesh()
            self.mesh_info = f"mesh not found ({mesh_path}); showing a housing-sized box"
        view = gl.GLViewWidget()
        view.setBackgroundColor(QtGui.QColor(246, 246, 248))
        view.setCameraPosition(distance=115, elevation=24, azimuth=-60)
        view.setMinimumSize(240, 220)
        grid = gl.GLGridItem()
        grid.setSize(120, 120)
        grid.setSpacing(10, 10)
        grid.setColor((0, 0, 0, 40))
        grid.translate(0, 0, -32)
        view.addItem(grid)

        md = gl.MeshData(vertexes=verts, faces=faces)
        self._mesh = gl.GLMeshItem(meshdata=md, smooth=False, shader=_register_shader(), color=ORANGE,
                                   drawEdges=False, glOptions="opaque")
        view.addItem(self._mesh)

        L = 34.0  # IMU body axes: X red, Y green, Z blue
        pos = np.array([[0, 0, 0], [L, 0, 0], [0, 0, 0], [0, L, 0], [0, 0, 0], [0, 0, L]], dtype=float)
        col = np.array([[0.85, 0.1, 0.1, 1]] * 2 + [[0.1, 0.6, 0.1, 1]] * 2 + [[0.1, 0.25, 0.9, 1]] * 2)
        self._axes = gl.GLLinePlotItem(pos=pos, color=col, width=3, mode="lines", antialias=True,
                                       glOptions="translucent")
        view.addItem(self._axes)
        self._gl = view
        self._apply()

    def is_rendering(self) -> bool:
        return bool(self.available and self._gl is not None and self._gl.isValid())

    def check_gl(self) -> None:
        """Call once after the window is shown: replace a dead GL context by a message."""
        if self.available and self._gl is not None and not self._gl.isValid():
            self.available = False
            self.message = "3D view unavailable: OpenGL context could not be created"
            self._gl.hide()
            self._show_message(self.layout())

    # ----- orientation -----
    def set_orientation(self, yaw: float, pitch: float, roll: float) -> None:
        self.last_ypr = (yaw, pitch, roll)
        self._apply()

    def set_mount(self, rx: float, ry: float, rz: float) -> None:
        self.mount = mount_matrix(rx, ry, rz)
        self._apply()

    def set_neutral(self) -> None:
        self.neutral = euler_zyx(*self.last_ypr)
        self._apply()

    def clear_neutral(self) -> None:
        self.neutral = None
        self._apply()

    def _apply(self) -> None:
        if self._gl is None:
            return
        y, p, r = self.last_ypr
        m = display_matrix(y, p, r, self.mount, self.neutral)
        body = display_matrix(y, p, r, np.eye(3), self.neutral)
        self._mesh.setTransform(QtGui.QMatrix4x4(*to_gl4x4(m)))
        self._axes.setTransform(QtGui.QMatrix4x4(*to_gl4x4(body)))
