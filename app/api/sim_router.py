"""
仿真结果查询路由 (sim_router 的一部分)

本模块定义了 GET /api/sim/result/{sim_id} 端点，
用于根据仿真 ID 从 Redis 结果流中查询已完成的仿真结果。
主要用于调试、历史结果获取或断线重连后补全数据。

依赖：
- RedisClient：通过 init() 注入
- protocol.pb：Protobuf 消息定义 (SimulationResult)
- SIM_RESULT：结果流名称常量 (例如 b"sim:result")
"""

from fastapi import APIRouter, HTTPException
from ..protocol import pb, SIM_RESULT
from ..redis_client import RedisClient

# 创建路由实例，前缀为 /api/sim，标签为 simulation
sim_router = APIRouter(prefix="/api/sim", tags=["simulation"])

# 全局 Redis 客户端引用，由 init() 注入
_redis: RedisClient = None

def init(redis: RedisClient):
    """
    初始化函数，在应用启动时由 main.py 的 lifespan 调用，
    将 Redis 客户端注入到本模块。

    :param redis: RedisClient 实例
    """
    global _redis
    _redis = redis

@sim_router.get("/result/{sim_id}")
async def get_result(sim_id: str):
    """
    根据仿真 ID 查询结果。
    从 Redis 结果流中读取最近 20 条消息，反序列化为 SimulationResult，
    对比 id 字段，若匹配则返回对应的 JSON 数据（包含距离网格、TL、特征声线等）。

    :param sim_id: 仿真结果 ID（由求解器生成，格式为 uuid 前8位）
    :return: 包含仿真结果的 JSON 对象
    :raises HTTPException: 如果 Redis 未连接或未找到匹配的结果，返回 500 或 404

    """

    # 检查 Redis 是否已连接
    if _redis is None:
        raise HTTPException(500, "Redis not connected")

    # 从结果流中读取最近 20 条消息（逆序，最新的在前）
    entries = await _redis.stream_read(SIM_RESULT, count=20)

    # 遍历每条消息
    for msg_id, raw in entries:
        # 兼容字符串编码（redis 可能返回 bytes 或 str）
        if isinstance(raw, str):
            raw = raw.encode("latin-1")
        res = pb.SimulationResult()
        try:
            res.ParseFromString(raw)        # 反序列化为 SimulationResult
        except Exception:
            continue             # 若解析失败（非预期格式），跳过该消息

        # 若匹配到指定的 id，则构造 JSON 返回
        if res.id == sim_id:
            return {
                "id": res.id,
                "source": res.source,
                "range_grid": list(res.range_grid),
                "tl": list(res.tl),
                "depth_grid": list(res.depth_grid),
                "tl_2d": list(res.tl_2d),
                "eigenray_delays": list(res.eigenray_delays),
                "eigenray_amps": list(res.eigenray_amps),
                "ir_depths": list(res.ir_depths),
                "ir_delays": list(res.ir_delays),
                "ir_grid": list(res.ir_grid),
                "tl_2d_coherent": list(res.tl_2d_coherent),
                # COMSOL 散射结果
                "scatter_angles": list(res.scatter_angles),
                "scatter_pattern": list(res.scatter_pattern),
                "scatter_field": list(res.scatter_field),
                "scatter_field_r": list(res.scatter_field_r),
                "scatter_field_z": list(res.scatter_field_z),
                "scatter_field_nr": res.scatter_field_nr,
                "scatter_field_nz": res.scatter_field_nz,
                "scatter_rays": list(res.scatter_rays),
                "scatter_ray_sizes": list(res.scatter_ray_sizes),
                "error": res.error,
            }

    # 遍历完所有消息仍未找到匹配
    raise HTTPException(404, f"Simulation {sim_id} not found")
