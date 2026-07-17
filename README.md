# 水下声学仿真平台

基于 FastAPI + Redis + Trame/PyVista 的水下目标探测可视化平台。

## 架构

```
POST /api/sim/run -> FastAPI -> Redis (sim:request)
                                  |
                            Bellhop 求解器
                                  |
                              Redis (sim:result)
                                  |
                          WebSocket -> Trame 前端
```

## 启动

### 1. Redis
redis-server

### 2. 后端
uvicorn app.main:app --reload --port 8000

### 3. 前端
python frontend/app.py --port 8080

## 扩展

* 加求解器: app/sim/<name>.py -> SimRegistry.register("name", Xxx())
* 加 API 路由: app/api/<new>.py -> main.py include_router
* 加前端面板: frontend/<panel>.py -> app.py layout

## 消息协议
app/protocol/message.proto (5 messages)
