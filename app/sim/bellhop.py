"""
3D Bellhop 等效求解器 - 三维射线追踪

本模块实现了一个简化的 3D 射线追踪仿真器，模拟声线在三维空间中的传播，
包括声速剖面插值、射线路径追踪、边界反射、接收器邻近检测和传播损失近似。
虽然不直接调用 Bellhop，但输出格式与 Bellhop 兼容，可用于前端可视化。
"""

import math
import uuid
import time
import numpy as np
from ..protocol import pb


class BellhopSimulator:
    """
    3D 射线追踪仿真器，实现 SimRegistry 接口。
    属性 name 用于标识仿真引擎，被 SimRegistry 注册。
    """

    name = "bellhop"

    def _interp_ssp(self, ssp: list, z: float) -> float:
        """
        根据给定深度 z 插值声速。

        ssp 格式: [depth0, speed0, depth1, speed1, ...]
        采用线性插值，若 z 超出深度范围则取最近端值。

        :param ssp: 声速剖面列表（深度-声速交替）
        :param z: 深度（负值表示水下，但本函数接收正值深度）
        :return: 声速 (m/s)
        """
        # 若数据不足，返回默认声速 1500 m/s
        if len(ssp) < 4:
            return 1500.0

        # 拆分为深度列表和声速列表
        depths = ssp[0::2]
        speeds = ssp[1::2]
        # 处理边界
        if z <= depths[0]:
            return speeds[0]
        if z >= depths[-1]:
            return speeds[-1]

        # 线性插值
        for i in range(len(depths) - 1):
            if depths[i] <= z <= depths[i + 1]:
                t = (z - depths[i]) / (depths[i + 1] - depths[i])
                return speeds[i] + t * (speeds[i + 1] - speeds[i])
        return speeds[-1]

    def _ray_trace_3d(self, x0, y0, z0, theta_deg, phi_deg, ssp,
                      max_range, bottom_depth, step=2.0, max_steps=5000):
        """
        追踪一条三维射线，从 (x0, y0, z0) 出发。

        :param x0, y0, z0: 起点坐标 (z 向下为负)
        :param theta_deg: 俯仰角 (度)，正值为向下
        :param phi_deg: 方位角 (度)，相对于 x 轴
        :param ssp: 声速剖面
        :param max_range: 水平最大距离，超过则停止
        :param bottom_depth: 海底深度（正值）
        :param step: 积分步长 (m)
        :param max_steps: 最大步数
        :return: (xs, ys, zs, times, amps) 五个列表
        """

        theta0 = math.radians(theta_deg)        # 俯仰角
        phi0 = math.radians(phi_deg)            # 方位角
        c0 = self._interp_ssp(ssp, z0)          # 起点声速

        xs, ys, zs, amps, times = [], [], [], [], []
        x, y, z, t = x0, y0, z0, 0.0
        amp = 1.0               # 初始幅度（后续因反射衰减）

        for _ in range(max_steps):
            xs.append(x)
            ys.append(y)
            zs.append(z)
            amps.append(amp)
            times.append(t)

            # 根据 Snell 定律计算当前深度处的俯仰角
            c = self._interp_ssp(ssp, z)
            costheta = c * math.cos(theta0) / c0
            costheta = max(-1.0, min(1.0, costheta))
            theta = math.acos(costheta)

            # 三维步进
            dx = step * math.cos(theta) * math.cos(phi0)
            dy = step * math.cos(theta) * math.sin(phi0)
            dz = step * math.sin(theta)              # z 向下为正，故负深度对应水下
            ds = math.sqrt(dx*dx + dy*dy + dz*dz)
            x += dx; y += dy; z += dz; t += ds / c

            # ----- 边界反射（海面和海底）-----
            if z <= 0:              # 到达海面
                z = -z              # 反射回水下
                theta = -theta
                amp *= 0.9          # 海面反射衰减
            if z >= bottom_depth:      # 到达海底
                z = 2*bottom_depth - z      # 反射
                theta = -theta
                amp *= 0.7               # 海底反射衰减
            # 水平距离超出范围则停止
            dist = math.sqrt((x-x0)**2 + (y-y0)**2)
            if dist > max_range:
                break

        return xs, ys, zs, times, amps

    async def run(self, req: pb.SimulationRequest) -> pb.SimulationResult:
        """
        执行仿真主入口，由 SimRegistry.dispatch 调用。

        :param req: SimulationRequest 消息，包含信号和信道参数
        :return: SimulationResult 消息
        """

        sig = req.signal
        ch = req.channel

        # 生成唯一结果 ID
        result_id = str(uuid.uuid4())[:8]

        # 提取参数，设置默认值
        freq = sig.frequency if sig.frequency > 0 else 3000.0
        src_d = ch.source_depth if ch.source_depth > 0 else 50.0
        rcv_d = ch.receiver_depth if ch.receiver_depth > 0 else 80.0
        max_r = ch.range if ch.range > 0 else 10000.0
        bot_d = ch.bottom_depth if ch.bottom_depth > 0 else 200.0
        bearing = float(ch.bearing)    # 修复：负方位角不再被钳成 0
        ssp = list(ch.ssp) if ch.ssp else [0.0, 1540.0, 100.0, 1520.0, 200.0, 1500.0]

        print(f"[Bellhop3D] sim={result_id} f={freq}Hz bearing={bearing}deg")

        # ----- 接收器位置（3D）-----
        rx = max_r * math.cos(math.radians(bearing))
        ry = max_r * math.sin(math.radians(bearing))
        rz = -rcv_d          # z 向下为负

        # ----- 射线发射：俯仰角由 min_angle/max_angle/nbeams 决定，方位角 -10°~10° -----
        min_ang = ch.min_angle if -180 < ch.min_angle < 180 else -20.0
        max_ang = ch.max_angle if -180 < ch.max_angle < 180 else 20.0
        if min_ang > max_ang:
            min_ang, max_ang = max_ang, min_ang    # 防御性交换
        nbeams = int(ch.nbeams) if ch.nbeams > 0 else 41   # 0=自动 → 41 条
        all_xyz = []            # 所有射线点，展平为 [x1,y1,z1, x2,y2,z2, ...]
        delays = []             # 特征声线时延
        amps = []                # 特征声线幅度
        for phi in np.arange(-10, 11, 2):        # 方位角
            for theta in np.linspace(min_ang, max_ang, nbeams):       # 俯仰角
                xs, ys, zs, ts, av = self._ray_trace_3d(
                    0, 0, -src_d, theta, phi, ssp, max_r, bot_d)

                # 将这条射线的所有点追加到 all_xyz
                for i in range(len(xs)):
                    all_xyz.extend([xs[i], ys[i], zs[i]])

                # ----- 检测特征声线：是否经过接收器附近 -----
                for i in range(len(xs) - 1):
                    # 取线段中点
                    mx = (xs[i] + xs[i+1]) / 2
                    my = (ys[i] + ys[i+1]) / 2
                    mz = (zs[i] + zs[i+1]) / 2
                    # 计算到接收器的水平距离 (忽略 y 方向，仅考虑 xz 平面)
                    d2rcv = math.sqrt((mx-rx)**2 + (mz-rz)**2)
                    if d2rcv < src_d * 10:      # 阈值与声源深度相关
                        delays.append(round(ts[i], 5))
                        amps.append(round(av[i], 4))
                        break           # 每条射线只记录第一个接近点

        # ----- 传播损失 (TL) 近似（球面扩展 + 吸收）-----
        n = 100
        rng = np.linspace(0, max_r, n)      # 距离网格
        tl = np.zeros(n)
        for i, r in enumerate(rng):
            if r < 100:
                tl[i] = 20 * math.log10(r + 1)
            else:
                # 吸收系数: 0.001 dB/m @ 1kHz，按频率^1.5 缩放
                tl[i] = round(20*math.log10(r) + 0.001*r*(freq/1000)**1.5, 2)

        # ----- 填充 Protobuf 结果 -----
        result = pb.SimulationResult()
        result.id = result_id; result.source = "bellhop"
        result.dimension = 3
        result.signal.CopyFrom(sig); result.channel.CopyFrom(ch)
        result.range_grid.extend(rng.tolist())
        result.tl.extend(tl.tolist())
        result.rays.extend(all_xyz)
        if delays:
            result.eigenray_delays.extend(delays)
            result.eigenray_amps.extend(amps)
        result.created_at = time.time()
        print(f"[Bellhop3D] done: {len(all_xyz)//3} 3D pts, {len(delays)} eigenrays")
        return result
