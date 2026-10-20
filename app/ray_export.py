"""
声线数据自动导出 (CSV)

仿真完成后由 worker 调用，将结果中的声线轨迹写入项目根目录 result/ 下，
文件名为 rays_<sim_id>.csv。

为保持数据简洁，CSV 仅包含四列：
    ray_id,x,y,z
- x/y/z 单位为米，z 以海面为 0、向上为正
- 同一 ray_id 的行按传播顺序排列
"""
import csv
import math
import re
from pathlib import Path

# 项目根目录：app/ray_export.py -> app/ -> 项目根
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULT_DIR = PROJECT_ROOT / "result"

# 声线起点判定半径 (m)，与前端 scene.py 的声线分组逻辑保持一致
_ORIGIN_RADIUS = 5.0


def _ray_groups(rays):
    """
    将扁平 [x0,y0,z0, x1,y1,z1, ...] 按声线起点分组。

    每条 Bellhop 声线均从源点 (x=0, y=0) 出发，因此以水平距离
    < _ORIGIN_RADIUS 判定新声线的起点。

    :return: [(start, end), ...]，每个元素是一条声线的点索引范围
    """
    n = len(rays) // 3
    if n == 0:
        return []

    starts = []
    prev_near = False
    for i in range(n):
        near = math.hypot(rays[3 * i], rays[3 * i + 1]) < _ORIGIN_RADIUS
        if near and not prev_near:
            starts.append(i)
        prev_near = near

    if not starts:
        starts = [0]
    elif starts[0] != 0:
        starts[0] = 0       # 保证第一条声线的起始点不会被丢弃

    ends = starts[1:] + [n]
    return list(zip(starts, ends))


def save_rays_csv(result, out_dir=None):
    """
    将仿真结果的声线轨迹保存为 result/rays_<sim_id>.csv。

    :param result: SimulationResult (protobuf 消息)
    :param out_dir: 可选输出目录，默认为项目根目录下的 result/
    :return: 写出的文件路径；无任何声线数据时返回 None
    """
    rays = list(result.rays)
    groups = _ray_groups(rays)
    if not groups:
        return None

    out_dir = Path(out_dir) if out_dir is not None else RESULT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # 结果 ID 用作文件名，过滤非法字符
    sim_id = re.sub(r"[^0-9A-Za-z_-]", "_", str(result.id or "")) or "result"
    path = out_dir / f"rays_{sim_id}.csv"

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["ray_id", "x", "y", "z"])
        for ray_id, (start, end) in enumerate(groups):
            for i in range(start, end):
                writer.writerow([
                    ray_id,
                    f"{rays[3 * i]:.3f}",
                    f"{rays[3 * i + 1]:.3f}",
                    f"{rays[3 * i + 2]:.3f}",
                ])
    return path
