"""
信号处理计算（后端）

基于本征声线（时延 × 幅度）构造信道冲激响应 h(t)，与所选波形
(CW / LFM / HFM) 卷积得到接收信号，再做匹配滤波（脉冲压缩），
输出：信道冲激响应、信道频响 |H(f)|、发射/接收信号、匹配滤波输出，
以及时延扩展 / 相干带宽 / BT 积等统计量。

注意：eigenray_amps 只有幅度（相位已在求解器侧取模），处理为包络级；
信道频响 |H(f)| = |Σ Aᵢ e^{-j2πfτᵢ}| 仍含时延相位，可反映频率选择性凹陷。
"""

import io
import base64
import matplotlib
import numpy as np
# 使用 'Agg' 后端，无需 GUI 环境
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import gridspec
# 图表文字统一用英文，避免 matplotlib 中文字体缺字形（方块）问题
# 右栏展示宽度有限（约 1/4 屏），提高 DPI 与字号，缩小显示后仍清晰
plt.rcParams.update({
    "figure.dpi": 150,
    "font.size": 12,
    "axes.grid": True,
    "grid.alpha": 0.3,
})


def _fig_to_src(fig):
    """将 Matplotlib 图形对象转换为 HTML <img> 可用的 Base64 图片源。"""
    buf = io.BytesIO()
    # 白底不透明：避免深色卡片/弹窗遮罩下图片透明区域透出背景
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=False,
                facecolor="white")
    buf.seek(0)
    src = base64.b64encode(buf.read()).decode()
    plt.close(fig)
    return f"data:image/png;base64,{src}"


def _waveform(kind, freq, bandwidth, duration, fs):
    """生成归一化发射波形 s(t)（CW / LFM / HFM）。"""
    n = int(round(duration * fs))
    t = np.arange(n) / fs
    f0 = freq - bandwidth / 2.0
    f1 = freq + bandwidth / 2.0
    if kind == "LFM":
        k = (f1 - f0) / duration
        s = np.cos(2 * np.pi * (f0 * t + 0.5 * k * t * t))
    elif kind == "HFM" and f1 > f0 > 0:
        # 双曲调频：瞬时频率 f(t) = f0·f1·T / (f1·T − (f1−f0)·t)
        phi = (2 * np.pi * f0 * f1 * duration / (f1 - f0)
               * np.log((f1 * duration) / (f1 * duration - (f1 - f0) * t)))
        s = np.cos(phi)
    else:  # CW（或带宽非法时的退化）
        s = np.cos(2 * np.pi * freq * t)
    peak = np.max(np.abs(s))
    return s / peak if peak > 0 else s


def process(frequency, bandwidth, duration, waveform, delays, amps,
            snr_db=None):
    """执行信号处理，返回 (png_src, stats_text)。

    Parameters
    ----------
    frequency : float      载波频率 (Hz)
    bandwidth : float      带宽 (Hz)
    duration : float       脉宽 (s)
    waveform : str         CW / LFM / HFM
    delays : list[float]   本征声线到达时 (s，绝对时延)
    amps : list[float]     本征声线幅度（相对值即可）
    snr_db : float|None    可选 AWGN 信噪比 (dB，相对最强路径)；None=无噪声
    """
    tau = np.asarray(delays, dtype=float)
    amp = np.asarray(amps, dtype=float)
    tau = tau - tau.min()                    # 绝对到达时 → 相对时延
    amp = amp / amp.max()                    # 归一化到最强路径

    # 采样率：10 倍于最高频率/带宽（保证波形不失真且计算量可控）
    fs = 10.0 * max(frequency, bandwidth, 100.0)
    n_s = int(round(duration * fs))
    t_s = np.arange(n_s) / fs
    s = _waveform(waveform, frequency, bandwidth, duration, fs)

    # ---- 接收信号 r(t) = Σ Aᵢ·s(t−τᵢ) ----
    n_pad = int(np.ceil(tau.max() * fs))
    r = np.zeros(n_s + n_pad)
    for a, ti in zip(amp, tau):
        i0 = int(round(ti * fs))
        r[i0:i0 + n_s] += a * s

    noise_added = False
    if snr_db is not None:
        r = r + 10.0 ** (-snr_db / 20.0) * np.random.randn(len(r))
        noise_added = True

    # ---- 匹配滤波（脉冲压缩）----
    y = np.convolve(r, s[::-1], mode="full") / max(np.sum(s * s), 1e-12)
    t_y = (np.arange(len(y)) - (n_s - 1)) / fs   # 单路径峰值出现在其 τ 处
    y_abs = np.abs(y)

    # ---- 信道频响 |H(f)| = |Σ Aᵢ e^{-j2πfτᵢ}| ----
    f_axis = np.linspace(0.0, 2.0 * max(frequency, bandwidth, 1.0), 2048)
    H = np.zeros_like(f_axis, dtype=complex)
    for a, ti in zip(amp, tau):
        H += a * np.exp(-1j * 2 * np.pi * f_axis * ti)
    H_db = 20 * np.log10(np.abs(H) + 1e-12)
    H_db -= H_db.max()

    # ---- 统计量 ----
    w = amp / (amp.sum() + 1e-12)
    tau_bar = float(np.sum(w * tau))
    tau_rms = float(np.sqrt(np.sum(w * (tau - tau_bar) ** 2)))
    b_c = 1.0 / max(tau_rms, 1e-9)
    peak_db = 20 * np.log10(amp.max() / max(amp.min(), 1e-12))
    stats = (f"路径数 {len(amp)} ｜ 时延扩展(均方根) {tau_rms * 1e3:.1f} ms ｜ "
             f"相干带宽 ≈ {b_c:.0f} Hz ｜ 最强/最弱路径 {peak_db:.1f} dB ｜ "
             f"波形 BT 积 {bandwidth * duration:.0f}")
    if noise_added:
        stats += f" ｜ AWGN SNR {snr_db:.0f} dB"

    # ---- 绘图（3 行：h(t) / |H(f)| / s(t) / r(t) / 匹配滤波）----
    fig = plt.figure(figsize=(10, 13))
    gs = gridspec.GridSpec(3, 2, figure=fig,
                           height_ratios=[1, 1, 1.35], hspace=0.55, wspace=0.25)
    ax0 = fig.add_subplot(gs[0, 0])
    ax0.stem(tau * 1e3, amp, basefmt=" ", markerfmt="C0o", linefmt="C0-")
    ax0.set_title("Channel impulse response h(t)")
    ax0.set_xlabel("Relative delay (ms)")
    ax0.set_ylabel("Amplitude (norm.)")

    ax1 = fig.add_subplot(gs[0, 1])
    ax1.plot(f_axis / 1e3, H_db)
    ax1.axvline(frequency / 1e3, color="r", ls="--", lw=0.8,
                label=f"Carrier {frequency/1e3:.0f} kHz")
    ax1.set_title("Channel frequency response |H(f)|")
    ax1.set_xlabel("Frequency (kHz)")
    ax1.set_ylabel("Relative amplitude (dB)")
    ax1.legend(fontsize=10)

    ax2 = fig.add_subplot(gs[1, 0])
    ax2.plot(t_s * 1e3, s, lw=0.8)
    ax2.set_title(f"Transmit signal ({waveform}, B={bandwidth/1e3:.1f} kHz, "
                  f"T={duration*1e3:.0f} ms)")
    ax2.set_xlabel("Time (ms)")
    ax2.set_ylabel("Amplitude")

    ax3 = fig.add_subplot(gs[1, 1])
    t_r = np.arange(len(r)) / fs
    ax3.plot(t_r * 1e3, r, lw=0.8)
    ax3.set_title("Received signal r(t) = h * s"
                  + (" (AWGN)" if noise_added else ""))
    ax3.set_xlabel("Relative time (ms)")
    ax3.set_ylabel("Amplitude")

    ax4 = fig.add_subplot(gs[2, :])
    ax4.plot(t_y * 1e3, y_abs, lw=0.8, color="C2")
    for a, ti in zip(amp, tau):
        ax4.axvline(ti * 1e3, color="gray", ls=":", lw=0.6, alpha=0.6)
    ax4.set_title("Matched filter output |y(t)| (dashed: path arrival times)")
    ax4.set_xlabel("Relative time (ms)")
    ax4.set_ylabel("Amplitude (peak ~1 per path)")
    ax4.set_xlim(t_y[0] * 1e3,
                 min(t_y[-1] * 1e3, (tau.max() + 2 * duration) * 1e3))

    return _fig_to_src(fig), stats
