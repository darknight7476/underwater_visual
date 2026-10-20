"""
WebSocket 管理模块

本模块负责管理 WebSocket 连接，将 Redis 流中的仿真结果实时广播给所有已连接的客户端。
支持：
- 接受客户端 WebSocket 连接，维护连接池
- 响应 ping/pong 心跳（保活）
- 订阅 Redis 结果流 (SIM_RESULT)，将每条新结果转为 JSON 并广播
- 自动清理失效连接

依赖：
- RedisClient：通过 init() 注入，用于订阅结果流
- protocol.pb：Protobuf 消息定义 (SimulationResult)
- SIM_RESULT：结果流名称常量 (例如 b"sim:result")
"""
import asyncio, json
from fastapi import WebSocket, WebSocketDisconnect
from ..protocol import pb, SIM_RESULT

# 全局 Redis 客户端引用（由 init 注入）
_redis = None
# 当前所有活跃的 WebSocket 连接集合
_connections: set = set()

def init(redis):
    """
      初始化函数，在应用启动时由 main.py 的 lifespan 调用，
      将 Redis 客户端注入到本模块。

      :param redis: RedisClient 实例
      """
    global _redis
    _redis = redis

async def ws_endpoint(websocket: WebSocket):
    """
    WebSocket 端点处理函数，由 FastAPI 的 /ws 路由调用。

    接受连接，将其加入连接池，并循环接收客户端消息（目前仅处理 ping 心跳）。
    当客户端断开时，从连接池中移除。

    :param websocket: WebSocket 连接对象
    """
    await websocket.accept()        # 接受 WebSocket 握手
    _connections.add(websocket)     # 加入连接池
    print(f"[WS] client connected ({len(_connections)} total)")
    try:
        # 持续接收客户端消息（阻塞循环）
        while True:
            data = await websocket.receive_text()
            if data == "ping":      # 若收到 ping，回复 pong（保活）
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        # 客户端正常断开时触发
        pass
    finally:
        # 无论何种原因断开，从连接池中移除该连接
        _connections.discard(websocket)

async def broadcast(payload: str):
    """
    向所有活跃的 WebSocket 客户端广播一条消息。

    遍历连接池，发送 JSON 字符串；若发送失败则标记为失效，
    在所有发送完成后统一从连接池中移除失效连接。

    :param payload: 要发送的 JSON 字符串（通常包含仿真结果）
    """
    # 记录失效连接
    global _connections
    stale = set()
    for ws in _connections:
        try:
            await ws.send_text(payload)
        except Exception:
            stale.add(ws)

    # 从连接池中移除所有失效连接
    _connections -= stale

async def redis_to_ws():
    """
    后台协程：订阅 Redis 结果流，并将每条新结果广播给所有 WebSocket 客户端。

    该协程在应用启动时被调用，持续运行直到被取消。
    订阅使用消费者组 "ws_group"，消费者名 "ws_1"。
    """

    # 定义消息处理回调
    async def on_result(msg_id: str, raw: bytes):
        """
        处理单条 Redis 消息：反序列化 SimulationResult，构造 JSON 并广播。

        :param msg_id: Redis 消息 ID（未直接使用，但保留）
        :param raw: 序列化后的 SimulationResult 二进制数据
        """
        try:
            res = pb.SimulationResult()
            res.ParseFromString(raw)             # 反序列化
            # 构造 JSON 载荷（包含前端所需的所有字段）
            payload = json.dumps({
                "type": "sim_result",
                "id": res.id,
                "source": res.source,
                "range_grid": list(res.range_grid),
                "rays": list(res.rays),
                "tl": list(res.tl),
                "depth_grid": list(res.depth_grid),
                "tl_2d": list(res.tl_2d),
                "eigenray_delays": list(res.eigenray_delays),
                "eigenray_amps": list(res.eigenray_amps),
                "ir_depths": list(res.ir_depths),
                "ir_delays": list(res.ir_delays),
                "ir_grid": list(res.ir_grid),
                "tl_2d_coherent": list(res.tl_2d_coherent),
                "ray_surface_bounces": list(res.ray_surface_bounces),
                "ray_bottom_bounces": list(res.ray_bottom_bounces),
                "eigenray_ray_indices": list(res.eigenray_ray_indices),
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
                "dimension": res.dimension
            })
            # 广播给所有 WebSocket 客户端
            await broadcast(payload)
        except Exception as e:
            print(f"[WS] broadcast error: {e}")

    # 订阅 Redis 结果流，使用消费者组机制（支持多实例负载均衡）
    # 当有新结果时，on_result 回调会被触发
    await _redis.subscribe(SIM_RESULT, on_result, group="ws_group", consumer="ws_1")
