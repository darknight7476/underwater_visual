"""
Redis 异步客户端封装

提供对 Redis 流 (Stream) 的异步操作，支持发布、订阅（消费者组）和读取历史消息。
主要用于后端各模块之间的解耦通信，例如：
- 仿真任务发布到任务流 (sim:task)
- 仿真结果发布到结果流 (sim:result)
- Worker 订阅任务流并执行
- 前端通过 Redis 订阅接收结果（或通过 WebSocket 转发）
"""
import asyncio
import os
from typing import Callable, Optional


def _redis_config():
    """
    从环境变量读取 Redis 连接配置，支持密码认证。

    :return: 配置字典，用于 aioredis.Redis 初始化
    """
    return {
        "host": os.getenv("REDIS_HOST", "127.0.0.1"),
        "port": int(os.getenv("REDIS_PORT", "6379")),
        "password": os.getenv("REDIS_PASSWORD", None) or None,          # 若为空字符串则转为 None
        "decode_responses": False,              # 保持字节串，避免解码开销
        "socket_keepalive": True,               # 保持长连接
        "retry_on_timeout": True,               # 超时自动重试
        "socket_connect_timeout": 5,            # 连接超时 5 秒
        "socket_timeout": 30,                   # 读写超时 30 秒
    }


class RedisClient:
    """
    Redis 异步客户端封装，专注于流 (Stream) 操作。
    提供连接管理、发布、订阅（消费者组）、历史读取等功能。
    """
    def __init__(self, config: Optional[dict] = None):
        """
        初始化 Redis 客户端。

        :param config: 可选配置字典，若不提供则使用环境变量默认配置
        """
        self._cfg = config or _redis_config()
        self._conn = None                   # aioredis.Redis 连接实例

    async def connect(self):
        """
        建立 Redis 连接，并发送 PING 验证连通性。
        若连接失败会抛出异常，由上层捕获处理。
        """

        import redis.asyncio as aioredis
        self._conn = aioredis.Redis(**self._cfg)
        await self._conn.ping()          # 测试连接
        host = self._cfg["host"]
        port = self._cfg["port"]
        pw = " (with password)" if self._cfg.get("password") else ""
        print(f"[Redis] connected {host}:{port}{pw}")

    async def disconnect(self):
        """
        关闭 Redis 连接，释放资源。
        """
        if self._conn:
            await self._conn.close()
            self._conn = None

    def fork(self):
        """
        为子线程/进程创建独立的 Redis 客户端实例。
        由于 aioredis 连接不能跨事件循环共享，每个线程需要自己的连接。

        :return: 新的 RedisClient 实例，配置与当前相同
        """
        return RedisClient(dict(self._cfg))

    async def publish(self, stream: str, data: bytes):
        """
       向指定的 Redis 流发布一条消息。

       :param stream: 流名称，例如 b"sim:task" 或 "sim:result"
       :param data: 消息内容（字节串），通常为 Protobuf 序列化后的数据
        """
        await self._conn.xadd(stream, {"data": data})

    async def subscribe(self, stream: str, callback,
                        group: str = "workers", consumer: str = "w1"):
        """
        订阅 Redis 流，使用消费者组模式（支持多个消费者负载均衡）。
        该方法是异步无限循环，直到被取消。

        :param stream: 流名称
        :param callback: 处理消息的回调函数，签名 async def callback(msg_id, raw_data)
        :param group: 消费者组名称
        :param consumer: 消费者名称（标识当前实例）
        """

        # 若当前没有连接，则创建（用于子线程或独立协程）
        if self._conn is None:
            await self.connect()
        try:
            # 尝试创建消费者组，若已存在则忽略异常
            await self._conn.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception:
            pass
        while True:
            try:
                # 阻塞读取消息，属于当前消费者组的未确认消息 (>)
                results = await self._conn.xreadgroup(
                    group, consumer, {stream: ">"}, count=1, block=5000)
                if results:
                    for _, entries in results:
                        for msg_id, fields in entries:
                            raw = fields.get(b"data", b"")
                            if isinstance(raw, str):
                                raw = raw.encode("latin-1")
                            # 调用回调函数处理消息
                            await callback(msg_id, raw)
                            # 确认消息已被处理 (ACK)
                            await self._conn.xack(stream, group, msg_id)
            except asyncio.CancelledError:
                # 被取消时退出循环
                break
            except Exception as e:
                # 出现异常（如连接断开），尝试重连
                print(f"[Redis] subscribe error: {e}, reconnecting in 3s...")
                try:
                    await self._conn.close()
                except Exception:
                    pass
                self._conn = None
                await asyncio.sleep(3)  # 等待后重连（下一次循环会重新 connect）

    async def stream_read(self, stream: str, count: int = 10) -> list:
        """
        读取流中最近的 N 条消息（逆序，即最新的在前）。

        :param stream: 流名称
        :param count: 获取消息数量
        :return: 列表，元素为 (msg_id, raw_data) 元组
        """
        results = await self._conn.xrevrange(stream, count=count)
        entries = []
        for msg_id, fields in results:
            raw = fields.get(b"data", b"")
            entries.append((msg_id, raw))
        return entries
