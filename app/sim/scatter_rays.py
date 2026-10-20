"""
镜面反射声线计算 (纯 NumPy，不依赖 COMSOL/MPh)

用于 COMSOL 散射求解器的声线可视化：平面波沿 +z 入射到球 / 圆柱 / 胶囊，
在每个命中点做一次镜面反射，然后沿反射方向传播到计算域边界。

坐标约定：
- 局部坐标系，z 轴向上，散射体中心位于 (0, 0, z_center)
- 入射方向 d = (0, 0, 1)
- 声线位于 x-z 平面 (y = 0)，x 为径向坐标
- 每条声线输出 3 个点: 起点 -> 命中点 -> 离开计算域的点
"""

from __future__ import annotations

import math
from typing import List, Tuple

import numpy as np


_GEOMETRY_TYPES = ("sphere", "cylinder", "capsule")


def _body_extent(geometry_type: str, radius: float, length: float) -> float:
    """散射体在 z 方向的最大半尺寸。"""
    if geometry_type == "sphere":
        return float(radius)
    return max(float(radius), float(length) / 2.0)


def _front_center_z(geometry_type: str, radius: float, length: float, z_center: float) -> float:
    """入射面 (朝向 -z 的一侧) 对应的球心/端面 z 坐标。

    - sphere: 球心
    - capsule: 前半球的球心 (圆柱段起点)
    - cylinder: 前端平面
    """
    if geometry_type == "sphere":
        return float(z_center)
    if geometry_type == "capsule":
        return float(z_center) - float(length) / 2.0 + float(radius)
    return float(z_center) - float(length) / 2.0


def _intersect_body(
    x0: float,
    z0: float,
    direction: np.ndarray,
    geometry_type: str,
    radius: float,
    length: float,
    z_center: float,
) -> Tuple[np.ndarray, np.ndarray] | None:
    """计算一条平行于 z 轴的入射声线与散射体的第一个交点。

    :return: (命中点, 外法线) 或 None (未命中)
    """
    r = float(radius)
    if abs(x0) >= 0.999 * r:  # 掠射/未命中，跳过
        return None

    if geometry_type == "cylinder":
        # 平端面: z = z_front, 法线指向 -z
        z_front = _front_center_z(geometry_type, radius, length, z_center)
        if z0 <= z_front:
            return np.array([x0, 0.0, z_front]), np.array([0.0, 0.0, -1.0])
        return None

    # sphere / capsule 的前半球面
    zc = _front_center_z(geometry_type, radius, length, z_center)
    dz = -math.sqrt(max(r * r - x0 * x0, 0.0))
    z_hit = zc + dz
    if z0 > z_hit:
        return None
    normal = np.array([x0, 0.0, z_hit - zc]) / r
    return np.array([x0, 0.0, z_hit]), normal


def reflect(direction: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """镜面反射: d' = d - 2 (d·n) n。"""
    d = np.asarray(direction, dtype=float)
    n = np.asarray(normal, dtype=float)
    n = n / np.linalg.norm(n)
    out = d - 2.0 * np.dot(d, n) * n
    norm = np.linalg.norm(out)
    return out / norm if norm > 0 else out


def _ray_box_exit(point: np.ndarray, direction: np.ndarray, half_size: float) -> np.ndarray:
    """从盒内一点沿 direction 射出到 [-half_size, half_size]^2 (x-z 平面) 的交点。"""
    t_candidates: List[float] = []
    for axis in (0, 2):
        if abs(direction[axis]) < 1e-12:
            continue
        bound = half_size if direction[axis] > 0 else -half_size
        t = (bound - point[axis]) / direction[axis]
        if t > 1e-9:
            t_candidates.append(t)
    if not t_candidates:
        return point.copy()
    t = min(t_candidates)
    exit_point = point + t * direction
    # 数值上限制在盒内
    exit_point[0] = float(np.clip(exit_point[0], -half_size, half_size))
    exit_point[2] = float(np.clip(exit_point[2], -half_size, half_size))
    return exit_point


def trace_specular_rays(
    geometry_type: str,
    radius: float,
    length: float = 0.0,
    z_center: float = 0.0,
    n_rays: int = 9,
    domain_radius: float = 0.0,
) -> Tuple[List[float], List[int]]:
    """计算平面波入射到散射体后的镜面反射声线。

    :param geometry_type: sphere | cylinder | capsule
    :param radius: 散射体半径 (m)
    :param length: 圆柱/胶囊总长度 (m)
    :param z_center: 散射体中心 z 坐标 (m)
    :param n_rays: 入射声线条数 (在 [-0.95R, 0.95R] 上均匀分布)
    :param domain_radius: 计算域半尺寸 (m)，<= 0 时自动取 3 倍体尺寸
    :return: (flat_xyz, sizes)
        flat_xyz: [x0,y0,z0, x1,y1,z1, ...]
        sizes: 每条声线的点数 (当前固定为 3)
    """
    if geometry_type not in _GEOMETRY_TYPES:
        raise ValueError(f"Unsupported geometry_type: {geometry_type}")
    radius = float(radius)
    length = float(length)
    z_center = float(z_center)
    n_rays = int(n_rays)
    if radius <= 0:
        raise ValueError("radius must be positive")
    if geometry_type in ("cylinder", "capsule") and length < 2.0 * radius:
        raise ValueError("length must be >= 2 * radius for cylinder/capsule")
    if n_rays < 1:
        raise ValueError("n_rays must be >= 1")

    body_extent = _body_extent(geometry_type, radius, length)
    rin = float(domain_radius)
    if rin <= 0:
        rin = 3.0 * body_extent
    if rin <= abs(z_center) + body_extent:
        raise ValueError("domain_radius is too small for the scatterer")

    # 入射起点：位于散射体前下方，并确保在计算域内
    z_start = z_center - body_extent - 1.5 * radius
    z_start = max(z_start, -rin + 1e-6)

    direction = np.array([0.0, 0.0, 1.0])
    flat: List[float] = []
    sizes: List[int] = []

    if n_rays == 1:
        impact_parameters = [0.0]
    else:
        impact_parameters = np.linspace(-0.95 * radius, 0.95 * radius, n_rays)

    for x0 in impact_parameters:
        hit = _intersect_body(x0, z_start, direction, geometry_type, radius, length, z_center)
        if hit is None:
            continue
        point, normal = hit
        if point[2] <= z_start:
            continue
        reflected = reflect(direction, normal)
        exit_point = _ray_box_exit(point, reflected, rin)

        for p in (np.array([x0, 0.0, z_start]), point, exit_point):
            flat.extend([float(p[0]), float(p[1]), float(p[2])])
        sizes.append(3)

    return flat, sizes


def geometry_extents(
    geometry_type: str, radius: float, length: float, z_center: float
) -> Tuple[float, float, float]:
    """返回 (体半径, z 最小值, z 最大值)。"""
    extent = _body_extent(geometry_type, radius, length)
    zc = float(z_center)
    return float(extent), zc - extent, zc + extent
