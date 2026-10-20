"""
SimRegistry - 求解器注册表

本模块实现了一个简单的注册表模式，用于管理不同的声学仿真求解器。
通过注册表，后端可以根据请求中的 source 字段动态选择并调用对应的仿真引擎。

扩展规则：
1. 在 app/sim/ 目录下创建新模块（例如 my_sim.py）
2. 实现一个类，包含 name 属性和 async def run(self, req) -> SimulationResult 方法
3. 在下方导入该模块，并调用 SimRegistry.register("name", MySimulator())

扩展规则:
  加新求解器 -> 创建 app/sim/<name>.py，实现:
    class XxxSimulator:
        async def run(self, req) -> SimulationResult: ...
  然后在下方添加 from . import <name> 即可自动注册
"""


from typing import Dict, Any
from ..protocol import pb


class SimRegistry:
    """
    仿真求解器注册表（单例模式，通过类方法操作）。
    """
    _registry: Dict[str, Any] = {}      # 存储注册的求解器实例

    @classmethod
    def register(cls, name: str, simulator):
        """
        注册一个求解器实例。

        :param name: 求解器标识字符串，对应请求中的 source 字段
        :param simulator: 求解器对象，必须实现 async def run(self, req) -> pb.SimulationResult
        """

        cls._registry[name] = simulator
        print(f"[SimRegistry] registered: {name}")

    @classmethod
    def get(cls, name: str):
        """
        根据名称获取求解器实例。

        :param name: 求解器名称
        :return: 求解器实例
        :raises ValueError: 如果未找到对应求解器
        """

        sim = cls._registry.get(name)
        if sim is None:
            raise ValueError(f"Unknown simulator: {name}, available: {list(cls._registry.keys())}")
        return sim

    @classmethod
    async def dispatch(cls, req: pb.SimulationRequest) -> pb.SimulationResult:
        """
        根据请求中的 source 字段，调度到对应的求解器执行。

        :param req: SimulationRequest Protobuf 消息
        :return: SimulationResult Protobuf 消息
        """
        sim = cls.get(req.source)
        return await sim.run(req)


# ── 注册内置求解器 (在类定义之后, 避免循环导入) ──
from . import bellhop as _bh            # 导入 bellhop 模块（使用别名，忽略 flake8 F401 警告）
SimRegistry.register("bellhop", _bh.BellhopSimulator())

# ── arlpy 驱动的 Bellhop 求解器 (调用本地 bellhop.exe) ──
from . import bellhop_arlpy as _bha
SimRegistry.register("bellhop_arlpy", _bha.BellhopArlpySimulator())

# ── aubellhop 驱动的 Bellhop 求解器 (arlpy 后继库, 调用本地 bellhop.exe) ──
from . import bellhop_aubellhop as _bhau
SimRegistry.register("bellhop_aubellhop", _bhau.BellhopAubellhopSimulator())
<<<<<<< HEAD
=======

# ── COMSOL 2D 轴对称平面波散射求解器 (MPh 子进程, COMSOL 6.2) ──
from . import comsol_scatter as _cs
SimRegistry.register("comsol_scatter", _cs.ComsolScatterSimulator())
>>>>>>> e8eee2b (v6)
