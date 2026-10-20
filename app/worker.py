"""
后台工作线程 (Worker) - 异步任务消费者

本模块负责启动一个独立的线程，在其中运行异步事件循环，
订阅 Redis 任务流 (SIM_REQUEST)，接收仿真任务，调用底层仿真库执行计算，
并将结果和状态更新发布到 Redis 流 (SIM_RESULT 和 SIM_STATUS)。

依赖：
- RedisClient：异步 Redis 操作封装
- protocol：Protobuf 消息定义 (SimulationRequest, SimulationResult, StatusUpdate)
- SimRegistry：仿真引擎注册中心，根据请求中的 source 字段调用对应的仿真实现
"""

import asyncio
from .protocol import pb, SIM_REQUEST, SIM_RESULT, SIM_STATUS
from .redis_client import RedisClient
from .sim import SimRegistry
from .ray_export import save_rays_csv


async def consume_loop(redis: RedisClient):
    """
        异步消费循环，在子线程的事件循环中运行。

        1. 建立独立的 Redis 连接（由调用者负责 fork 或 connect）
        2. 订阅 SIM_REQUEST 流，注册回调 on_request
        3. 对每条任务消息执行：
           - 解析 SimulationRequest
           - 发布 "running" 状态更新
           - 调用 SimRegistry.dispatch 执行仿真
           - 发布 SimulationResult
           - 发布 "done" 或 "failed" 状态更新
           - 自动将声线轨迹保存为 result/rays_<sim_id>.csv

        :param redis: RedisClient 实例（通常由 fork 创建，不共享连接）
        """
    async def on_request(msg_id, raw: bytes):
        """
        处理单条任务消息。
        :param msg_id: 消息 ID（用于 ACK）
        :param raw: 序列化后的 SimulationRequest 数据
        """
        # 反序列化请求
        req = pb.SimulationRequest()
        req.ParseFromString(raw)
        print(f"[Worker] request source={req.source}")

        # --- 1. 发送 "running" 状态 ---
        status = pb.StatusUpdate()
        status.id = req.source          # 用 source 作为任务标识
        status.status = "running"
        status.progress = 0.0
        await redis.publish(SIM_STATUS, status.SerializeToString())

        try:
            # --- 2. 执行仿真 ---
            result = await SimRegistry.dispatch(req)

            # --- 3. 发送结果 (SIM_RESULT) ---
            # 求解器可能返回带 error 的结果（例如 COMSOL 失败）；仍发布结果，
            # 以便前端能显示具体错误，而不是只收到一个不可见的 failed 状态。
            await redis.publish(SIM_RESULT, result.SerializeToString())

            # --- 4. 发送 "done" / "failed" 状态 ---
            if getattr(result, "error", ""):
                status.status = "failed"
                status.progress = 0.0
            else:
                status.status = "done"
                status.progress = 1.0
            await redis.publish(SIM_STATUS, status.SerializeToString())

            # --- 5. 自动保存声线数据 (CSV -> 项目根目录 result/) ---
            # 导出失败不影响仿真结果发布。
            # 散射声线的分组约定与 Bellhop 不同，跳过通用导出。
            if result.source == "comsol_scatter":
                print("[Worker] comsol_scatter result, Bellhop ray CSV skipped")
            else:
                try:
                    path = save_rays_csv(result)
                    if path is not None:
                        print(f"[Worker] rays saved: {path}")
                    else:
                        print("[Worker] no ray data, CSV skipped")
                except Exception as e:
                    print(f"[Worker] ray export warning: {e}")

            print(f"[Worker] done result={result.id}")
        except Exception as e:
            # --- 若出错，发送 "failed" 状态 ---
            print(f"[Worker] error: {e}")
            status.status = "failed"
            await redis.publish(SIM_STATUS, status.SerializeToString())
    # 在子线程事件循环中建立连接
    await redis.connect()
    # 订阅任务流，回调函数为 on_request
    await redis.subscribe(SIM_REQUEST, on_request)


def start_worker(redis: RedisClient):
    """
    启动 Worker 线程。

    :param redis: 主线程中的 RedisClient 实例
    :return: 线程对象
    """

    import threading

    # 为子线程创建独立的 Redis 客户端（避免连接跨事件循环共享）
    worker_redis = redis.fork()

    def _run():
        # 每个线程需有独立的事件循环
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(consume_loop(worker_redis))

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    print("[Worker] started")
    return t
