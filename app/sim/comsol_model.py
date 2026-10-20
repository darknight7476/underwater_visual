"""
COMSOL 2D 轴对称平面波散射模型构建与结果导出。

本模块只操作 COMSOL Java API 对象 ``j``（由 MPh 提供），不在顶层 import MPh，
因此可以被主进程安全导入。所有标签/属性均基于 COMSOL 6.2 实测：

- 几何：``axisymmetric(True)``，矩形/圆/布尔运算
- 物理：PressureAcoustics + BackgroundPressureField (UserDefined)
- 吸收：coordSystem 下的 PML（ScalingType=Cylindrical）
- 求解：Frequency study + j.sol().runAll()
- 导出：result().export() Data 节点，location=grid

注意：COMSOL 中全局参数 ``R`` 与气体常数冲突，因此本模块使用 ``Rbody``。
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Any, List, Tuple

import numpy as np


_GEOMETRY_TYPES = ("sphere", "cylinder", "capsule")


@dataclass
class ScatterParams:
    """散射求解参数（父进程与子进程共用）。"""

    sim_id: str = "unknown"
    frequency: float = 10000.0
    sound_speed: float = 1500.0
    density: float = 1000.0
    geometry_type: str = "sphere"
    radius: float = 0.5
    length: float = 1.0
    z_center: float = 0.0
    domain_radius: float = 0.0
    pml_thickness: float = 0.0
    mesh_hmax: float = 0.0
    n_angles: int = 181
    n_field_r: int = 129
    n_field_z: int = 129
    n_rays: int = 9
    impedance: float = 0.0
    max_bounces: int = 1

    # 派生量
    lambda0: float = 0.0
    body_extent: float = 0.0
    rin: float = 0.0
    rout: float = 0.0
    dpml: float = 0.0
    hmax: float = 0.0
    hmin: float = 0.0

    def derive(self) -> "ScatterParams":
        self.geometry_type = str(self.geometry_type or "sphere").strip().lower()
        if self.geometry_type not in _GEOMETRY_TYPES:
            raise ValueError(f"geometry_type must be one of {_GEOMETRY_TYPES}")
        self.frequency = float(self.frequency)
        self.sound_speed = float(self.sound_speed)
        self.density = float(self.density)
        self.radius = float(self.radius)
        self.length = float(self.length)
        self.z_center = float(self.z_center)
        if self.frequency <= 0:
            raise ValueError("frequency must be > 0")
        if self.sound_speed <= 0:
            raise ValueError("sound_speed must be > 0")
        if self.density <= 0:
            raise ValueError("density must be > 0")
        if self.radius <= 0:
            raise ValueError("radius must be > 0")
        if self.geometry_type == "sphere":
            self.length = 2.0 * self.radius
        else:
            if self.length <= 0:
                self.length = 2.0 * self.radius
            if self.length < 2.0 * self.radius:
                raise ValueError("length must be >= 2 * radius for cylinder/capsule")
        if self.max_bounces not in (0, 1):
            raise ValueError("max_bounces: v1 only supports 1 reflection")
        self.max_bounces = 1
        if self.impedance < 0:
            raise ValueError("impedance must be >= 0 (0 = sound hard)")

        self.lambda0 = self.sound_speed / self.frequency
        self.body_extent = max(self.radius, self.length / 2.0)
        auto_rin = abs(self.z_center) + max(3.0 * self.body_extent, 5.0 * self.lambda0)
        self.rin = float(self.domain_radius) if self.domain_radius > 0 else auto_rin
        if self.rin <= abs(self.z_center) + self.body_extent:
            raise ValueError("domain_radius is too small for the scatterer")
        self.dpml = float(self.pml_thickness) if self.pml_thickness > 0 else max(
            0.5 * self.lambda0, 0.1 * self.rin
        )
        self.rout = self.rin + self.dpml
        self.hmax = float(self.mesh_hmax) if self.mesh_hmax > 0 else min(
            self.lambda0 / 6.0, self.dpml / 5.0
        )
        if self.hmax <= 0:
            raise ValueError("mesh_hmax must be > 0")
        self.hmin = self.hmax / 10.0

        self.n_angles = int(self.n_angles) if self.n_angles > 0 else 181
        self.n_field_r = int(self.n_field_r) if self.n_field_r > 0 else 129
        self.n_field_z = int(self.n_field_z) if self.n_field_z > 0 else 129
        self.n_rays = int(self.n_rays) if self.n_rays > 0 else 9
        if not (9 <= self.n_angles <= 721):
            raise ValueError("n_angles must be in [9, 721]")
        if not (8 <= self.n_field_r <= 301) or not (8 <= self.n_field_z <= 301):
            raise ValueError("n_field_r/n_field_z must be in [8, 301]")
        if not (1 <= self.n_rays <= 101):
            raise ValueError("n_rays must be in [1, 101]")
        return self

    @classmethod
    def from_request(cls, req, sim_id: str = "unknown") -> "ScatterParams":
        sc = req.scatter
        p = cls(
            sim_id=sim_id,
            frequency=req.signal.frequency,
            sound_speed=sc.sound_speed or 1500.0,
            density=sc.density or 1000.0,
            geometry_type=sc.geometry_type or "sphere",
            radius=sc.radius or 0.5,
            length=sc.length,
            z_center=sc.z_center,
            domain_radius=sc.domain_radius,
            pml_thickness=sc.pml_thickness,
            mesh_hmax=sc.mesh_hmax,
            n_angles=sc.n_angles,
            n_field_r=sc.n_field_r,
            n_field_z=sc.n_field_z,
            n_rays=sc.n_rays,
            impedance=sc.impedance,
            max_bounces=sc.max_bounces,
        )
        return p.derive()


def _set(feature: Any, prop: str, value: Any, tag: str = "") -> None:
    """设置 COMSOL 属性，失败时给出带上下文的错误。"""
    try:
        feature.set(prop, value)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"COMSOL set {tag or feature}.{prop}={value!r} failed: {exc}") from exc


def _rect(g: Any, tag: str, r: float, zmin: float, height: float) -> Any:
    f = g.create(tag, "Rectangle")
    _set(f, "size", [str(r), str(height)], tag)
    _set(f, "pos", ["0", str(zmin)], tag)
    return f


def _build_params(j: Any, p: ScatterParams) -> None:
    for name, value in {
        "f0": f"{p.frequency}[Hz]",
        "c0": f"{p.sound_speed}[m/s]",
        "rho0": f"{p.density}[kg/m^3]",
        "Rbody": f"{p.radius}[m]",
        "Lbody": f"{p.length}[m]",
        "zbody": f"{p.z_center}[m]",
        "Rin": f"{p.rin}[m]",
        "Rout": f"{p.rout}[m]",
        "dPML": f"{p.dpml}[m]",
        "hmax": f"{p.hmax}[m]",
        "hmin": f"{p.hmin}[m]",
    }.items():
        j.param().set(name, value)


def _build_geometry(j: Any, p: ScatterParams) -> Tuple[List[int], List[int]]:
    """构建几何并返回 (fluid_domains, pml_domains)。"""
    j.component().create("comp1", True)
    j.component("comp1").geom().create("geom1", 2)
    g = j.component("comp1").geom("geom1")
    g.axisymmetric(True)

    _rect(g, "inner", p.rin, -p.rin, 2.0 * p.rin)
    _rect(g, "inner_cut", p.rin, -p.rin, 2.0 * p.rin)
    _rect(g, "outer", p.rout, -p.rout, 2.0 * p.rout)

    gt = p.geometry_type
    if gt == "sphere" or (gt == "capsule" and p.length <= 2.0 * p.radius + 1e-12):
        c = g.create("body", "Circle")
        c.set("r", str(p.radius))
        c.set("pos", ["0", str(p.z_center)])
    elif gt == "cylinder":
        b = g.create("body", "Rectangle")
        b.set("size", [str(p.radius), str(p.length)])
        b.set("pos", ["0", str(p.z_center - p.length / 2.0)])
    else:  # capsule with L > 2R
        r, length, zc = p.radius, p.length, p.z_center
        front_z = zc - length / 2.0 + r
        rear_z = zc + length / 2.0 - r
        cf = g.create("cap_front", "Circle")
        cf.set("r", str(r))
        cf.set("pos", ["0", str(front_z)])
        cr = g.create("cap_rear", "Circle")
        cr.set("r", str(r))
        cr.set("pos", ["0", str(rear_z)])
        rb = g.create("rect_body", "Rectangle")
        rb.set("size", [str(r), str(length - 2.0 * r)])
        rb.set("pos", ["0", str(front_z)])
        u = g.create("body", "Union")
        u.selection("input").set(["cap_front", "cap_rear", "rect_body"])

    fluid = g.create("fluid", "Difference")
    fluid.selection("input").set("inner")
    fluid.selection("input2").set("body")
    pmlg = g.create("pml_dom", "Difference")
    pmlg.selection("input").set("outer")
    pmlg.selection("input2").set("inner_cut")
    g.run()

    n_domains = int(g.getNDomains())
    if n_domains != 2:
        raise RuntimeError(f"expected 2 domains (fluid + PML), got {n_domains}")

    # 用 r > Rin 的 Box 选择唯一识别 U 形 PML 环
    csel = j.component("comp1").selection()
    boxes = [
        (p.rin + 1e-6, p.rout - 1e-6, -p.rout + 1e-6, p.rout - 1e-6),
        (0.0, p.rout - 1e-6, p.rin + 1e-6, p.rout - 1e-6),
        (0.0, p.rout - 1e-6, -p.rout + 1e-6, -p.rin - 1e-6),
    ]
    pml_doms: List[int] = []
    for i, (x0, x1, y0, y1) in enumerate(boxes):
        tag = f"probe_pml_{i}"
        try:
            box = csel.create(tag, "Box")
            for k, v in [
                ("entitydim", "2"),
                ("xmin", str(x0)),
                ("xmax", str(x1)),
                ("ymin", str(y0)),
                ("ymax", str(y1)),
                ("condition", "intersects"),
            ]:
                _set(box, k, v, tag)
            doms = [int(d) for d in box.entities()]
            if doms:
                pml_doms = sorted(set(doms))
                break
        except Exception:
            continue
        finally:
            try:
                csel.remove(tag)
            except Exception:
                pass
    if not pml_doms:
        raise RuntimeError("cannot identify PML domain; check geometry/PML selection")
    fluid_doms = [d for d in range(1, n_domains + 1) if d not in pml_doms]
    if len(fluid_doms) != 1:
        raise RuntimeError(f"cannot identify fluid domain, pml={pml_doms}, fluid={fluid_doms}")
    return fluid_doms, pml_doms


def _build_physics(j: Any, p: ScatterParams, fluid_doms: List[int]) -> Any:
    ph = j.component("comp1").physics().create("acpr", "PressureAcoustics", "geom1")
    ph = j.component("comp1").physics("acpr")

    # 背景平面波：沿 +z 传播的 1 Pa 入射波
    bpf = ph.create("bpf1", "BackgroundPressureField")
    _set(bpf, "PressureFieldType", "UserDefined", "bpf1")
    _set(bpf, "p", "1[Pa]*exp(-i*2*pi*f0/c0*z)", "bpf1")
    bpf.selection().set(fluid_doms)

    # 可选法向阻抗边界（默认声硬）
    if p.impedance > 0:
        imp = ph.create("imp1", "Impedance")
        front_z = p.z_center - p.body_extent
        csel = j.component("comp1").selection()
        tag = "probe_body_bnd"
        try:
            ball = csel.create(tag, "Ball")
            for k, v in [
                ("entitydim", "1"),
                ("posx", "0"),
                ("posy", str(front_z)),
                ("r", str(max(0.02 * p.radius, 1e-4))),
                ("condition", "intersects"),
            ]:
                _set(ball, k, v, tag)
            bnds = [int(b) for b in ball.entities()]
        finally:
            try:
                csel.remove(tag)
            except Exception:
                pass
        if not bnds:
            raise RuntimeError("cannot identify scatterer boundary for impedance")
        _set(imp, "Zn", f"{p.impedance}[Pa*s/m]", "imp1")
        imp.selection().set(bnds)
    return ph


def _build_material(j: Any, p: ScatterParams, all_doms: List[int]) -> None:
    mat = j.component("comp1").material().create("mat1", "Common")
    mat.propertyGroup("def").set("soundspeed", "c0")
    mat.propertyGroup("def").set("density", "rho0")
    try:
        mat.selection().set(all_doms)
    except Exception:
        pass


def _build_pml(j: Any, p: ScatterParams, pml_doms: List[int]) -> None:
    pml = j.component("comp1").coordSystem().create("pml1", "PML")
    _set(pml, "ScalingType", "Cylindrical", "pml1")
    _set(pml, "dmax", ["dPML", "dPML"], "pml1")
    pml.selection().set(pml_doms)


def _estimate_elements(p: ScatterParams) -> float:
    """粗略估计三角形单元数，用于避免灾难性的大网格。"""
    body_area = math.pi * p.radius * p.radius  # 保守估计
    area = 2.0 * p.rin * p.rin - body_area
    return max(area, 0.0) * 2.0 / (p.hmax * p.hmax)


def _build_mesh(j: Any, p: ScatterParams) -> None:
    n_est = _estimate_elements(p)
    if n_est > 1.5e6:
        raise ValueError(
            f"estimated mesh elements {n_est:.0f} exceed limit 1.5e6; "
            "increase mesh_hmax or reduce domain_radius"
        )
    mesh = j.component("comp1").mesh().create("mesh1", "geom1")
    ftri = mesh.create("ftri1", "FreeTri")
    sz = ftri.create("size1", "Size")
    _set(sz, "custom", "on", "size1")
    _set(sz, "hmax", "hmax", "size1")
    _set(sz, "hmin", "hmin", "size1")
    mesh.run()


def _build_study(j: Any) -> None:
    std = j.study().create("std1")
    freq = std.create("freq", "Frequency")
    freq.set("plist", "f0")


def solve(j: Any) -> None:
    sol = j.sol().create("sol1")
    sol.study("std1")
    sol.createAutoSequence("std1")
    sol.runAll()


def build_model(j: Any, p: ScatterParams) -> Tuple[List[int], List[int]]:
    """构建完整模型（不含求解）。返回 (fluid_doms, pml_doms)。"""
    _build_params(j, p)
    fluid_doms, pml_doms = _build_geometry(j, p)
    _build_physics(j, p, fluid_doms)
    _build_material(j, p, fluid_doms + pml_doms)
    _build_pml(j, p, pml_doms)
    _build_mesh(j, p)
    _build_study(j)
    return fluid_doms, pml_doms


def export_field_grid(j: Any, p: ScatterParams, path: str) -> None:
    """导出 r-z 规则网格上的 |p_sc| (Pa) 到 CSV。"""
    datasets = [str(t) for t in j.result().dataset().tags()]
    data_tag = "dset1" if "dset1" in datasets else (datasets[0] if datasets else "dset1")
    ex = j.result().export().create("data1", "Data")
    ex.set("data", data_tag)
    ex.set("location", "grid")
    ex.set("expr", ["abs(p)"])
    ex.set("gridx2", f"range(0,{p.rin / (p.n_field_r - 1)},{p.rin})")
    ex.set("gridy2", f"range({-p.rin},{2.0 * p.rin / (p.n_field_z - 1)},{p.rin})")
    ex.set("filename", os.path.abspath(path))
    ex.set("header", "on")
    ex.set("ifexists", "overwrite")
    ex.run()


def parse_field_export(path: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """解析 COMSOL Data 导出 CSV。

    文件包含若干 ``%`` 注释行和一个表头行，列顺序为 R,Z,|p|。
    这里按坐标列重建规则网格，不假设行顺序。
    """
    rows: List[Tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("%"):
                continue
            parts = line.split(",")
            if len(parts) < 3:
                continue
            try:
                rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
            except ValueError:
                continue
    if not rows:
        raise RuntimeError("COMSOL field export is empty")
    arr = np.asarray(rows, dtype=float)
    r_axis = np.unique(arr[:, 0])
    z_axis = np.unique(arr[:, 1])
    field = np.full((len(z_axis), len(r_axis)), np.nan, dtype=float)
    ri = np.searchsorted(r_axis, arr[:, 0])
    zi = np.searchsorted(z_axis, arr[:, 1])
    field[zi, ri] = arr[:, 2]
    return r_axis, z_axis, field


def _bilinear(
    r_axis: np.ndarray, z_axis: np.ndarray, values: np.ndarray,
    r_pts: np.ndarray, z_pts: np.ndarray,
) -> np.ndarray:
    out = np.full(len(r_pts), np.nan, dtype=float)
    for i, (rv, zv) in enumerate(zip(r_pts, z_pts)):
        if not (r_axis[0] <= rv <= r_axis[-1] and z_axis[0] <= zv <= z_axis[-1]):
            continue
        ir = np.interp(rv, r_axis, np.arange(len(r_axis)))
        iz = np.interp(zv, z_axis, np.arange(len(z_axis)))
        i0 = int(np.floor(ir))
        j0 = int(np.floor(iz))
        i1 = min(i0 + 1, len(r_axis) - 1)
        j1 = min(j0 + 1, len(z_axis) - 1)
        fr = ir - i0
        fz = iz - j0
        v = (
            (1 - fr) * (1 - fz) * values[j0, i0]
            + fr * (1 - fz) * values[j0, i1]
            + (1 - fr) * fz * values[j1, i0]
            + fr * fz * values[j1, i1]
        )
        out[i] = v
    return out


def sample_arc(
    r_axis: np.ndarray, z_axis: np.ndarray, field: np.ndarray, p: ScatterParams
) -> Tuple[np.ndarray, np.ndarray]:
    """在流体域内的圆弧上采样散射场，计算 0..180° 的双站目标强度，并镜像到 0..360°。"""
    r_arc = 0.9 * p.rin
    # 若散射体不在原点，缩小采样半径，确保圆弧仍在计算域内
    if abs(p.z_center) + r_arc > 0.98 * p.rin:
        r_arc = max(0.0, 0.98 * p.rin - abs(p.z_center))
    if r_arc <= p.body_extent:
        raise ValueError("sampling arc is inside the scatterer; increase domain_radius")

    theta = np.linspace(0.0, 180.0, p.n_angles)
    r_pts = r_arc * np.sin(np.deg2rad(theta))
    z_pts = p.z_center + r_arc * np.cos(np.deg2rad(theta))
    ps = _bilinear(r_axis, z_axis, field, r_pts, z_pts)
    # 用最近有效值替换 NaN，避免整条指向性被少量无效点破坏
    if np.isnan(ps).any():
        finite = np.isfinite(ps)
        if finite.any():
            idx = np.where(finite)[0]
            ps = np.interp(np.arange(len(ps)), idx, ps[idx])
        else:
            ps = np.zeros_like(ps)
    ts = 20.0 * np.log10(np.maximum(r_arc * np.abs(ps), 1e-12))

    # 轴对称：镜像成 0..360°（0..180, 179..1）
    angles_full = np.concatenate([theta, theta[-2:0:-1]])
    ts_full = np.concatenate([ts, ts[-2:0:-1]])
    return angles_full, ts_full
