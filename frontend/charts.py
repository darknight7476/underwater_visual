"""
SSP + multipath charts (matplotlib -> base64 PNG)

本模块负责将仿真结果中的声速剖面 (SSP) 数据和特征声线信息
使用 Matplotlib 绘制成静态图表，并转换为 Base64 编码的 PNG 图片源
以便在 Trame 前端中以 <img> 标签直接显示
"""

import io
import base64
import json
import matplotlib
import numpy as np
# 使用 'Agg' 后端，无需 GUI 环境，适合服务器端绘图
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# 设置 Matplotlib 全局样式：DPI、字号、边框颜色、网格等
plt.rcParams.update({
    "figure.dpi": 100,
    "font.size": 9,
    "axes.edgecolor": "#cccccc",
    "axes.grid": True,
    "grid.alpha": 0.3
})

def _fig_to_src(fig):
    """
    将 Matplotlib 图形对象转换为可直接在 HTML <img> 中使用的 Base64 图片源。

    :param fig: matplotlib.figure.Figure 对象
    :return: 字符串，形如 "data:image/png;base64,xxxxx"
    """

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True)
    buf.seek(0)
    src = base64.b64encode(buf.read()).decode()
    plt.close(fig)              # 关闭图形释放内存
    return f"data:image/png;base64,{src}"

def build_ssp_chart_src(state):
    """
       根据 state 中的 SSP 字符串绘制声速剖面图。
       解析 state.ssp，格式为 "深度1,声速1,深度2,声速2,..."
       例如 "0,1540,100,1520,200,1500" 表示：
         深度0m 声速1540m/s，深度100m 声速1520m/s，深度200m 声速1500m/s
       绘制折线图，深度轴反转（从上到下增大），并添加标签和标题。

       :param state: Trame 的状态对象
       :return: Base64 图片源字符串，若数据不足则返回空字符串
       """

    ssp_str = str(getattr(state, "ssp", "0,1540,100,1520,200,1500"))
    vals = [float(x) for x in ssp_str.split(",") if x.strip()]
    # 至少需要两组 (深度, 声速) 才能绘制，即至少 4 个数值
    if len(vals) < 4:
        return ""

    # 偶数索引为深度，奇数索引为声速
    depths = vals[0::2]; speeds = vals[1::2]
    fig, ax = plt.subplots(figsize=(4.5, 3))
    ax.plot(speeds, depths, "b-o", markersize=5, linewidth=1.5)
    ax.invert_yaxis()           # 深度坐标从上到下增大
    ax.set_xlabel("Speed (m/s)"); ax.set_ylabel("Depth (m)")
    ax.set_title("SSP", pad=8)
    fig.tight_layout()
    return _fig_to_src(fig)

def build_multipath_chart_src(state):
    """
    根据 state 中的特征声线时延 (eigen_delays) 和幅度 (eigen_amps)
    绘制多径到达结构柱状图。

    eigen_delays 和 eigen_amps 是 JSON 字符串格式的列表，
    从后端计算结果中获取。每个声线对应一个 (delay, amp) 对。

    :param state: Trame 的状态对象
    :return: Base64 图片源字符串，若无有效数据则返回空字符串
    """
    # 从 state 中读取 JSON 字符串，若为空或 None 则用空列表
    delays = json.loads(state.eigen_delays) if getattr(state, "eigen_delays", None) and state.eigen_delays != "[]" else []
    amps = json.loads(state.eigen_amps) if getattr(state, "eigen_amps", None) and state.eigen_amps != "[]" else []

    # 必须有时延和幅度，且长度相同
    if not delays or len(delays) != len(amps):
        return ""

    # 过滤 NaN / Inf
    delays = [d for d in delays if isinstance(d, (int, float)) and np.isfinite(d)]
    amps = [a for a in amps if isinstance(a, (int, float)) and np.isfinite(a)]
    if not delays or len(delays) != len(amps):
        return ""

    fig, ax = plt.subplots(figsize=(4.5, 2))
    # 计算柱宽：若有多条声线，取最大时延的 1/30，但至少有 0.0005 秒宽度
    max_d = max(delays)
    bw = max(0.0005, max_d / 30.0) if max_d > 0 else 0.001
    ax.bar(delays, amps, width=bw, color="#2196f3", alpha=0.85)
    ax.set_xlabel("Delay (s)"); ax.set_ylabel("Amplitude")
    ax.set_title("Multipath Arrival", pad=8)
    fig.tight_layout()
    return _fig_to_src(fig)
