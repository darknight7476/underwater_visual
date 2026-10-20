"""
Redis stream -> Trame state 更新 (支持密码, 带重连)

本模块负责启动一个后台线程，异步订阅 Redis 流 (Stream)，
接收后端仿真结果（Protobuf 序列化数据），解析后通过
server.controller.on_data_update 回调更新前端状态。
支持密码认证、自动重连、超时处理。
"""

import json
import asyncio
import threading
import os


def start_redis_subscriber(server):
    """
       启动一个守护线程，在其中运行异步订阅循环。

       :param server: Trame server 对象
       :return: 线程对象
       """
    main_loop = asyncio.get_event_loop()

    async def _subscribe_loop():
        """
        异步订阅循环，持续监听 Redis 流 'sim:result'。

        :param server: Trame server 对象，用于获取 controller 回调
        """
        # 从环境变量读取 Redis 配置，若无则使用默认本地参数
        cfg = {
            "host": os.getenv("REDIS_HOST", "127.0.0.1"),
            "port": int(os.getenv("REDIS_PORT", "6379")),
            "password": os.getenv("REDIS_PASSWORD", None) or None,  # 若为空字符串则转为 None
            "decode_responses": False,  # 保持字节串，避免解码问题
            "socket_keepalive": True,
            "socket_timeout": 10,
        }
        try:
            # 延迟导入 redis.asyncio，避免未安装时启动失败
            import redis.asyncio as aioredis
            r = aioredis.Redis(**cfg)
            await r.ping()  # 测试连接是否成功
            host = cfg["host"]
            port = cfg["port"]
            print(f"[redis_hook] connected {host}:{port}")
        except Exception as e:
            print(f"[redis_hook] connection failed ({e}), will retry on read")

            # 连接失败时不退出循环，在下面的 xread 中会因异常而重试
            # 但此处没有 r 对象，需要 return？实际上如果连接失败，无法继续，所以直接返回，
            # 调用者会捕获异常后休眠重试
            await asyncio.sleep(5)

        # 从最新消息开始读取（$ 表示只接收新消息）
        last_id = b"$"
        while True:
            try:
                # 阻塞读取流，最多等待 5 秒，每次最多取 1 条消息
                # streams 参数为 {流名: 起始ID}，此处为 b"sim:result"

                results = await r.xread(streams={b"sim:result": last_id}, count=1, block=5000)
                if results:
                    # results 结构: [(stream_name, [(msg_id, fields), ...])]
                    for _, entries in results:
                        for msg_id, fields in entries:
                            last_id = msg_id  # 更新为最新消息 ID，用于下次读取
                            raw = fields.get(b"data", b"")

                            # 导入 protobuf 定义（延迟导入，避免循环依赖）
                            from app.protocol import pb
                            res = pb.SimulationResult()
                            try:
                                # 兼容字符串编码
                                if isinstance(raw, str):
                                    raw = raw.encode("latin-1")
                                res.ParseFromString(raw)  # 反序列化 Protobuf

                                # 构造 Python 字典，供前端使用
                                data = {
                                    "id": res.id,
                                    "source": res.source,
                                    "error": res.error,
                                    "tl": list(res.tl),
                                    "range_grid": list(res.range_grid),
                                    "depth_grid": list(res.depth_grid),
                                    "tl_2d": list(res.tl_2d),
                                    "eigenray_delays": list(res.eigenray_delays),
                                    "eigenray_amps": list(res.eigenray_amps),
                                    "rays": list(res.rays),
                                    "ir_depths": list(res.ir_depths),
                                    "ir_delays": list(res.ir_delays),
                                    "ir_grid": list(res.ir_grid),
                                    "tl_2d_coherent": list(res.tl_2d_coherent),
                                    # ── 声线参数筛选元数据 (v2026-07) ──
                                    "ray_surface_bounces": list(res.ray_surface_bounces),
                                    "ray_bottom_bounces": list(res.ray_bottom_bounces),
                                    # ── 声线显示模式支持 (v2026-07) ──
                                    "eigenray_ray_indices": list(res.eigenray_ray_indices),
                                    # ── COMSOL 散射结果 (v2026-10) ──
                                    "scatter_angles": list(res.scatter_angles),
                                    "scatter_pattern": list(res.scatter_pattern),
                                    "scatter_field": list(res.scatter_field),
                                    "scatter_field_r": list(res.scatter_field_r),
                                    "scatter_field_z": list(res.scatter_field_z),
                                    "scatter_field_nr": res.scatter_field_nr,
                                    "scatter_field_nz": res.scatter_field_nz,
                                    "scatter_rays": list(res.scatter_rays),
                                    "scatter_ray_sizes": list(res.scatter_ray_sizes),
                                }

                                # 调用在主 app 中注册的回调，更新 Trame state
                                main_loop.call_soon_threadsafe(server.controller.on_data_update, data)
                            except Exception as e:
                                print(f"[redis_hook] parse error: {e}")
                                await asyncio.sleep(3)
            except asyncio.CancelledError:
                # 线程被取消时退出循环
                break
            except Exception as e:
                # 其他异常（如连接断开）则等待 3 秒后重试
                print(f"[redis_hook] stream error: {e}, reconnecting in 3s...")
                await asyncio.sleep(3)
    def _run():
        # 每个线程需有独立的事件循环
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_subscribe_loop())
    t = threading.Thread(target=_run, daemon=True)

    t.start()
    print("[redis_hook] subscriber started")
    return t
