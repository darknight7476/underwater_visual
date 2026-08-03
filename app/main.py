"""
后端 FastAPI 应用入口

本模块负责创建并配置 FastAPI 应用，管理应用生命周期（连接 Redis、初始化路由、启动后台 Worker），
并挂载 WebSocket 端点。作为后端服务的核心入口，整合了信号处理、仿真调度和结果推送等功能。
"""

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from .redis_client import RedisClient               # Redis 客户端封装（异步）
from .api.signal_router import signal_router        # 信号生成相关路由
from .api.sim_router import sim_router              # 仿真运行相关路由
from .api.dsp_router import dsp_router              # 信号处理路由 (匹配滤波等)
from .api import ws as ws_module                    # WebSocket 处理模块
from .worker import start_worker                    # 后台工作线程/协程启动函数


# 创建全局 Redis 客户端实例，供整个应用使用
redis = RedisClient()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
     异步上下文管理器，用于管理 FastAPI 应用的生命周期事件。
     - 启动时：连接 Redis，初始化各路由模块（注入 Redis 依赖），启动后台 Worker。
     - 关闭时：断开 Redis 连接。
     """
    # ------ 启动阶段 ------
    await redis.connect()           # 建立 Redis 连接（支持异步）

    # 导入各路由模块的 init 函数（延迟导入避免循环依赖）
    from .api.signal_router import init as sig_init
    from .api.sim_router import init as sim_init
    from .api.ws import init as ws_init

    # 将 Redis 客户端注入到各路由模块，使其能够使用 Redis 发布/订阅
    sig_init(redis)
    sim_init(redis)
    ws_init(redis)

    # 启动后台 Worker（负责从任务队列拉取仿真任务并执行）
    start_worker(redis)

    # 生成器在此处暂停，应用开始接收请求
    yield

    # ------ 关闭阶段 ------
    await redis.disconnect()            # 清理 Redis 连接

# 创建 FastAPI 应用实例，配置标题、版本和生命周期管理器
app = FastAPI(
    title="Underwater Acoustic Sim",
    version="0.1.0",
    lifespan=lifespan
)

# 添加 CORS 中间件，允许所有来源的跨域请求（开发环境配置，生产环境应限制）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

# 注册路由
app.include_router(signal_router)
app.include_router(sim_router)
app.include_router(dsp_router)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket 端点，用于实时通信（如进度推送、日志流等）。
    具体实现委托给 ws_module.ws_endpoint。
    """
    await ws_module.ws_endpoint(websocket)

@app.get("/")
async def root():
    """
    根路径健康检查 / 信息接口。
    """
    return {
        "app": "Underwater Acoustic Simulation Platform",
        "version": "0.1.0"
    }
