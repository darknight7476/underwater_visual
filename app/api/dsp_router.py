"""
信号处理路由模块

POST /api/dsp/process - 接收本征声线数据与信号参数，执行匹配滤波等
信号处理，返回图表 PNG (base64) 与统计文本。不依赖 Redis，无需 init()。

请求体示例：
{
  "signal": {"frequency": 3000, "bandwidth": 500, "duration": 0.1,
             "waveform": "LFM"},
  "delays": [3.315, 3.318, ...],   # 本征声线到达时 (s)
  "amps":   [0.92, 0.31, ...],     # 本征声线幅度
  "snr_db": 10                     # 可选：AWGN 信噪比 (dB)，null=无噪声
}
"""

from fastapi import APIRouter, HTTPException
from ..dsp import process

dsp_router = APIRouter(prefix="/api", tags=["dsp"])


@dsp_router.post("/dsp/process")
async def process_dsp(body: dict):
    """基于本征声线数据执行信号处理（匹配滤波/脉冲压缩），返回图表与统计。"""
    sig = body.get("signal", {})
    delays = [float(x) for x in body.get("delays", [])]
    amps = [float(x) for x in body.get("amps", [])]
    if not delays or len(delays) != len(amps):
        raise HTTPException(400, "delays/amps 为空或长度不一致")
    snr = body.get("snr_db")
    if snr in (None, ""):
        snr_db = None
    else:
        try:
            snr_db = float(snr)
        except (TypeError, ValueError):
            raise HTTPException(400, f"snr_db 非法: {snr!r}")
    try:
        chart, stats = process(
            frequency=float(sig.get("frequency", 3000.0)),
            bandwidth=float(sig.get("bandwidth", 500.0)),
            duration=float(sig.get("duration", 0.1)),
            waveform=str(sig.get("waveform", "CW")).upper(),
            delays=delays,
            amps=amps,
            snr_db=snr_db,
        )
    except Exception as e:
        raise HTTPException(500, f"信号处理失败: {e}")
    return {"chart": chart, "stats": stats}
