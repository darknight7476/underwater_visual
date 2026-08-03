"""
信号处理计算包

基于本征声线（时延 × 幅度）构造信道冲激响应，做波形生成、卷积、
匹配滤波（脉冲压缩）与信道频响分析，供 /api/dsp/process 接口调用。

用法：from app.dsp import process
"""
from .processor import process

__all__ = ["process"]
