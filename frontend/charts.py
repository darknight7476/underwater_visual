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
    # 白底不透明：避免深色卡片/弹窗遮罩下图片透明区域透出背景
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=False,
                facecolor="white")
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

    # 过滤 NaN / Inf（成对过滤，保证配对正确）
    pairs = [(d, a) for d, a in zip(delays, amps)
             if isinstance(d, (int, float)) and isinstance(a, (int, float))
             and np.isfinite(d) and np.isfinite(a)]
    if not pairs:
        return ""
    delays, amps = zip(*pairs)

    fig, ax = plt.subplots(figsize=(4.5, 2))
    # 按时延排序，避免错乱
    pairs = sorted(zip(delays, amps), key=lambda x: x[0])
    delays_sorted, amps_sorted = zip(*pairs)
    delays, amps = list(delays_sorted), list(amps_sorted)

    # 转为相对时延（减去最先到达时间，第一条路径视为 t=0）
    t0 = delays[0]
    delays = [d - t0 for d in delays]

    # 竖线图（stem），避免柱状图重叠问题
    markerline, stemlines, baseline = ax.stem(delays, amps,
                                              linefmt="#2196f3",
                                              markerfmt="o",
                                              basefmt="gray")
    plt.setp(stemlines, linewidth=1.2)
    plt.setp(markerline, markersize=4)
    # 叠加包络连线（自适应分桶取峰值，解决远距离多径密集导致的线条杂乱）
    n_pts = len(delays)
    total_span = delays[-1] - delays[0]
    if n_pts >= 8 and total_span > 0:
        # 桶宽自适应：约 total_span/80，限制在 [0.5ms, 5ms]
        bin_width = max(0.0005, min(0.005, total_span / 80))
        n_bins = max(8, min(120, int(total_span / bin_width) + 1))
        edges = np.linspace(delays[0], delays[-1] + 1e-12, n_bins + 1)
        bin_centers = (edges[:-1] + edges[1:]) / 2
        bin_peaks = np.zeros(n_bins)
        for i in range(n_bins):
            mask = (np.array(delays) >= edges[i]) & (np.array(delays) < edges[i + 1])
            if np.any(mask):
                bin_peaks[i] = np.max(np.array(amps)[mask])
        valid = bin_peaks > 0
        if np.any(valid):
            ax.plot(bin_centers[valid], bin_peaks[valid],
                    color="#ff6f00", linewidth=1.0, alpha=0.6)
    else:
        ax.plot(delays, amps, color="#ff6f00", linewidth=1.0,
                marker="o", markersize=3, alpha=0.5)
    ax.set_xlabel("Relative delay (s)"); ax.set_ylabel("Amplitude")
    ax.set_title("Multipath Arrival", pad=8)
    ax.margins(x=0.05)  # x轴左右留5%边距，避免原点与y轴重叠
    fig.tight_layout()
    return _fig_to_src(fig)

def build_ir_heatmap_chart_src(state):
    """
    根据 state 中 ir_depths / ir_delays / ir_grid 绘制多径冲激响应热力图。
    热力图以深度为 Y 轴、时延为 X 轴、颜色表示归一化幅度，
    直观显示接收器处全深度范围内的多径到达结构。

    :param state: Trame 的状态对象
    :return: Base64 图片源字符串，若无有效数据则返回空字符串
    """
    import json

    ir_depths = json.loads(state.ir_depths) if getattr(state, "ir_depths", None) and state.ir_depths != "[]" else []
    ir_delays = json.loads(state.ir_delays) if getattr(state, "ir_delays", None) and state.ir_delays != "[]" else []
    ir_grid = json.loads(state.ir_grid) if getattr(state, "ir_grid", None) and state.ir_grid != "[]" else []

    if not ir_depths or not ir_delays or not ir_grid:
        return ""

    n_depths = len(ir_depths)
    n_delays = len(ir_delays)
    if len(ir_grid) != n_depths * n_delays:
        return ""

    # Reshape 1-D grid back to 2-D
    grid_2d = np.array(ir_grid).reshape(n_depths, n_delays)

    # 转为相对时延（减去最小值）
    t0 = ir_delays[0]
    ir_delays = [d - t0 for d in ir_delays]

    fig, ax = plt.subplots(figsize=(4.5, 3.5))
    # pcolormesh with reversed y-axis (0 at top = surface)
    X, Y = np.meshgrid(ir_delays, ir_depths)
    # PowerNorm gamma < 1 拉伸低幅度区域，让稀疏的非零值更明显
    from matplotlib.colors import PowerNorm
    pc = ax.pcolormesh(X, Y, grid_2d, shading="auto",
                       cmap="YlOrRd",
                       norm=PowerNorm(gamma=0.4, vmin=0, vmax=1))
    ax.invert_yaxis()
    ax.set_xlabel("Relative delay (s)"); ax.set_ylabel("Depth (m)")
    ax.set_title("Multipath IR (depth × delay)", pad=8)

    # Colour bar
    cbar = fig.colorbar(pc, ax=ax, pad=0.02, shrink=0.85)
    cbar.set_label("Norm. amplitude")

    fig.tight_layout()
    return _fig_to_src(fig)
