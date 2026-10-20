"""
仿真任务路由模块 (sim_router)

本模块定义了两个 API 端点：
1. POST /api/sim/run - 接收前端提交的仿真参数，构造 Protobuf 请求并发布到 Redis 任务流
2. GET /api/health - 健康检查

依赖：
- RedisClient：通过 init() 注入，用于发布任务消息
- protocol.pb：Protobuf 消息定义 (SimulationRequest)
- SIM_REQUEST：任务流名称常量 (例如 b"sim:task")
"""

from fastapi import APIRouter, HTTPException
from ..protocol import pb, SIM_REQUEST
from ..redis_client import RedisClient

# 创建路由实例，前缀为 /api，标签为 signal
signal_router = APIRouter(prefix="/api", tags=["signal"])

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


@signal_router.post("/sim/run")
async def run_simulation(body: dict):
    """
    接收前端 POST 请求，解析 JSON 参数，构造 SimulationRequest，
    序列化为二进制，发布到 Redis 任务流。

    :param body: 前端传入的 JSON 对象，包含 source, signal, channel
    :return: 状态信息 {"status": "queued", "source": req.source}
    :raises HTTPException: Redis 未连接或参数错误时抛出 500 错误
    """
    # 检查 Redis 是否已连接
    if _redis is None:
        raise HTTPException(500, "Redis not connected")
    try:
        # ----- 1. 创建 Protobuf 请求对象 -----
        req = pb.SimulationRequest()

        # ----- 2. 填充 source 字段 -----
        req.source = body.get("source", "bellhop_arlpy")

        # ----- 3. 填充信号参数 (SignalParams) -----
        sig = body.get("signal", {})
        req.signal.frequency = sig.get("frequency", 3000.0)
        req.signal.bandwidth = sig.get("bandwidth", 500.0)
        req.signal.duration = sig.get("duration", 0.1)
        req.signal.source_level = sig.get("source_level", 180.0)
        req.signal.waveform = sig.get("waveform", "CW")

        # ----- 4. 填充信道参数 (ChannelConfig) -----
        ch = body.get("channel", {})
        req.channel.source_depth = ch.get("source_depth", 50.0)
        req.channel.receiver_depth = ch.get("receiver_depth", 80.0)
        req.channel.range = ch.get("range", 10000.0)
        req.channel.bottom_depth = ch.get("bottom_depth", 200.0)
        req.channel.bearing = ch.get("bearing", 0.0)

        # SSP 是 repeated 字段，逐个添加
        for v in ch.get("ssp", []):
            req.channel.ssp.append(float(v))

        # 海底参数与射线角度（新增字段）
        req.channel.bottom_soundspeed = ch.get("bottom_soundspeed", 1600.0)
        req.channel.bottom_density = ch.get("bottom_density", 1600.0)
        req.channel.bottom_absorption = ch.get("bottom_absorption", 0.1)
        req.channel.min_angle = ch.get("min_angle", -20.0)
        req.channel.max_angle = ch.get("max_angle", 20.0)

        # ---- Bellhop 扩展参数 (v2026-08) ----
        req.channel.nbeams = int(ch.get("nbeams", 0))       # 0 = 自动
        req.channel.soundspeed_interp = str(
            ch.get("soundspeed_interp", "linear"))
        req.channel.bottom_roughness = float(
            ch.get("bottom_roughness", 0.0))
        for v in ch.get("bathymetry", []):
            req.channel.bathymetry.append(float(v))
        req.channel.depth_interp = str(ch.get("depth_interp", "linear"))
        for v in ch.get("surface", []):
            req.channel.surface.append(float(v))
        req.channel.surface_interp = str(
            ch.get("surface_interp", "linear"))
        for v in ch.get("tx_directionality", []):
            req.channel.tx_directionality.append(float(v))

        # ---- COMSOL 散射参数 (v2026-10) ----
        # Bellhop 请求不携带此块，保留默认值即可（Bellhop 求解器忽略它）
        sc = body.get("scatter", {}) or {}
        req.scatter.geometry_type = str(sc.get("geometry_type", "sphere"))
        req.scatter.radius = float(sc.get("radius", 0.5))
        req.scatter.length = float(sc.get("length", 1.0))
        req.scatter.z_center = float(sc.get("z_center", 0.0))
        req.scatter.sound_speed = float(sc.get("sound_speed", 1500.0))
        req.scatter.density = float(sc.get("density", 1000.0))
        req.scatter.domain_radius = float(sc.get("domain_radius", 0.0))
        req.scatter.pml_thickness = float(sc.get("pml_thickness", 0.0))
        req.scatter.mesh_hmax = float(sc.get("mesh_hmax", 0.0))
        req.scatter.n_angles = int(sc.get("n_angles", 181))
        req.scatter.n_field_r = int(sc.get("n_field_r", 129))
        req.scatter.n_field_z = int(sc.get("n_field_z", 129))
        req.scatter.n_rays = int(sc.get("n_rays", 9))
        req.scatter.impedance = float(sc.get("impedance", 0.0))
        req.scatter.max_bounces = int(sc.get("max_bounces", 1))

        # ----- 5. 波束形成相干/非相干标志 -----
        req.coherent = bool(body.get("coherent", False))

        # ----- 6. 序列化并发布到 Redis 任务流 -----
        raw = req.SerializeToString()               # 将 Protobuf 对象转为二进制
        await _redis.publish(SIM_REQUEST, raw)      # 发布到任务流

        # ----- 6. 返回成功响应（任务已入队）-----
        return {"status": "queued", "source": req.source}
    except Exception as e:
        # 任何异常（如序列化错误、Redis 发布失败）均返回 500
        raise HTTPException(500, f"Failed: {e}")

@signal_router.get("/health")
async def health():
    """
    健康检查端点，用于检测服务是否正常运行。
    :return: {"status": "ok"}
    """
    return {"status": "ok"}
