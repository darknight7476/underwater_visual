"""
Trame 前端入口 - 三栏布局

本模块定义了基于 Trame 的水下声学仿真平台前端界面。
它负责：
- 提供信号参数和信道参数的配置面板
- 显示水下声场场景 (3D 或 2D 可视化)
- 展示 SSP (声速剖面) 图和多径到达结构图
- 与后端 (FastAPI) 通过 HTTP 和 Redis 通信，驱动仿真计算并更新结果
"""
# ── 先创建 server 并锁定 client_type ──
# Trame 支持 Vue2 和 Vue3，这里强制使用 Vue2 以确保与现有组件兼容
import os, sys
# 将项目根目录加入 Python 路径，以便导入 frontend 包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trame.app import get_server as _get_server
server = _get_server()
server.client_type = "vue2"

# ── 再导入 UI 组件 ──
from trame.ui.vuetify import VAppLayout           # Vuetify 风格的布局
from trame.widgets import vuetify, html           # 界面元素
from frontend.signal_panel import build_signal_panel        # 左侧信号控制面板
from frontend.scene import build_scene, update_scene        # 中间场景可视化 (构建与更新)
from frontend.charts import (build_ssp_chart_src, build_multipath_chart_src,
                             build_ir_heatmap_chart_src,
                             build_scatter_polar_chart_src,
                             build_scatter_field_chart_src)      # 生成图表 Base64 数据
from frontend.redis_hook import start_redis_subscriber      # 启动 Redis 订阅线程

# 后端 API 地址（可用环境变量覆盖，便于测试/部署）
API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

# 获取状态和控制器对象
state, ctrl = server.state, server.controller

# 设置浏览器标题栏
state.trame__title = "水下声学仿真平台"

# 定义默认的信号参数 (频率、带宽、脉宽、声源级、波形)
SIG = {
        "frequency": 3000,
        "bandwidth": 500,
        "duration": 0.1,
        "source_level": 180,
        "waveform": "CW"}

# 定义默认的信道参数 (源深、接收深、距离、海底深度、声速剖面、方位角)
CH = {
        "source_depth": 50,
        "receiver_depth": 80,
        "range": 1000,
        "bottom_depth": 200,
        "ssp": "0,1540,50,1525,100,1520,200,1500",      # 深度-声速对，用逗号分隔
        "bearing": 0,
        "bottom_soundspeed": 1600,
        "bottom_density": 1600,
        "bottom_absorption": 0.1,
        "min_angle": -20,
        "max_angle": 20,
        # ── Bellhop 扩展参数 (v2026-08) ──
        "nbeams": 0,                                    # 波束数, 0 = 自动
        "soundspeed_interp": "linear",                  # linear / spline
        "bottom_roughness": 0.0,                        # 海底粗糙度 (m rms)
        "bathymetry": "",                               # 空 = 固定水深
        "depth_interp": "linear",                       # linear / curvilinear
        "surface": "",                                  # 空 = 平海面
        "surface_interp": "linear",                     # linear / curvilinear
        "tx_directionality": "",                        # 空 = 全向
        }

# 将所有参数挂载到 state 上，供前端输入控件绑定 (v-model)
for k, v in {**SIG, **CH}.items():
    setattr(state, k, v)

# 其他状态变量：仿真状态、传播损失数据、射线数据、特征声线时延/幅度等
state.sim_status = "idle"               # idle / running / done / error:...
state.env_upload_msg = ""               # .env 上传解析结果提示
state.bathymetry_file = []              # 海底地形文件上传（VFileInput v_model）
state.surface_file = []                 # 海面剖面文件上传（VFileInput v_model）
state.bathymetry_upload_msg = ""        # 海底地形上传解析结果提示
state.surface_upload_msg = ""           # 海面剖面上传解析结果提示
state.tl_data = "[]"                    # 传播损失矩阵 (JSON 字符串, 1D 向后兼容)
state.tl_x = "[]"                       # 距离网格 (JSON 字符串)
state.ray_data = "[]"                   # 射线轨迹数据 (JSON 字符串)
state.eigen_delays = "[]"               # 特征声线时延
state.eigen_amps = "[]"                 # 特征声线幅度
state.ir_depths = "[]"                  # IR 热力图深度坐标
state.ir_delays = "[]"                  # IR 热力图时延网格
state.ir_grid = "[]"                    # IR 热力图幅度网格
state.depth_grid = "[]"                 # 2D TL 深度坐标
state.tl_2d = "[]"                      # 2D TL 场数据 (行优先展平，非相干)
state.tl_2d_coherent = "[]"             # 2D 相干 TL 场数据
state.ssp_chart_src = ""                # SSP 图表的 Base64 图片源
state.multipath_chart_src = ""          # 多径到达图的 Base64 图片源
state.ir_heatmap_src = ""               # 多径冲激响应热力图的 Base64 图片源
state.dsp_snr = ""                      # 可选 AWGN 信噪比 (dB)，空 = 无噪声
state.dsp_chart_src = ""                # 信号处理图表 (匹配滤波) 的 Base64 图片源
state.dsp_stats = "信号处理：运行仿真后自动生成"  # 信号处理统计文本
state.dsp_dialog = False                # 信号处理大图弹窗开关
state.ray_mode = "all"                  # 声线显示模式: "off" / "all" / "eigen"
state.tl_mode = "incoherent"            # TL 显示模式: "off" / "incoherent" / "coherent"

# ── 声线参数筛选器 ──────────────────────────────────────────────────────
state.ray_surface_bounces = "[]"        # 各射线组的海面反射次数
state.ray_bottom_bounces = "[]"         # 各射线组的海底反射次数

state.filter_rays_enabled = False       # 是否启用筛选
state.filter_surface_bounces_max = 2    # 海面反射次数上限
state.filter_bottom_bounces_max = 2     # 海底反射次数上限

state.eigenray_ray_indices = "[]"       # 本征声线对应的射线组索引

# ── 求解器 / COMSOL 散射状态 (v2026-10) ──────────────────────────
state.sim_source = "bellhop_arlpy"
state.sim_source_items = ["bellhop_arlpy","comsol_scatter"]

state.sc_geometry_type = "sphere"
state.sc_geometry_items = ["sphere", "cylinder", "capsule"]
state.sc_radius = 0.5
state.sc_length = 1.0
state.sc_z_center = 0.0
state.sc_sound_speed = 1500.0
state.sc_density = 1000.0
state.sc_domain_radius = 0.0
state.sc_pml_thickness = 0.0
state.sc_mesh_hmax = 0.0
state.sc_n_angles = 181
state.sc_n_field_r = 129
state.sc_n_field_z = 129
state.sc_n_rays = 9
state.sc_impedance = 0.0

state.result_view = "channel"           # channel | scatter
state.scatter_angles = "[]"
state.scatter_pattern = "[]"
state.scatter_field = "[]"
state.scatter_field_r = "[]"
state.scatter_field_z = "[]"
state.scatter_field_nr = 0
state.scatter_field_nz = 0
state.scatter_rays = "[]"
state.scatter_ray_sizes = "[]"
state.scatter_polar_chart_src = ""
state.scatter_field_chart_src = ""
state.scatter_status = ""
state.error_msg = ""


def on_show_toggle(**kwargs):
    """
    当显示开关变化时重新渲染 3D 场景
    """
    update_scene(state)
state.change("ray_mode")(on_show_toggle)
state.change("tl_mode")(on_show_toggle)
# state.change("bathymetry")(on_show_toggle)   # 编辑地形时即时刷新 3D 折线
# state.change("surface")(on_show_toggle)      # 编辑海面时即时刷新 3D 折线

def on_filter_change(**kwargs):
    """
    声线筛选参数变化时重新渲染 3D 场景
    """
    update_scene(state)
state.change("filter_rays_enabled")(on_filter_change)
state.change("filter_surface_bounces_max")(on_filter_change)
state.change("filter_bottom_bounces_max")(on_filter_change)

def on_source_change(**kwargs):
    """切换仿真引擎时同步中间 3D 视图模式（不重置已有结果）。"""
    state.result_view = "scatter" if str(state.sim_source) == "comsol_scatter" else "channel"
    update_scene(state)
state.change("sim_source")(on_source_change)

def _parse_flat(text):
    """
    解析逗号分隔的数值文本为浮点数列表；空或非法输入返回 []
    (用于 SSP / 海底地形 / 海面剖面 / 声源指向性 等剖面类参数)
    """
    try:
        return [float(x) for x in str(text).split(",") if x.strip()]
    except Exception:
        return []

# 点击「运行仿真」时需要清空的上一轮结果状态
# (SSP 图来自输入参数，不属于仿真结果，保留)
_RESULT_RESET = {
    # 3D 场景：传播损失与声线
    "tl_data": "[]", "tl_x": "[]", "depth_grid": "[]",
    "tl_2d": "[]", "tl_2d_coherent": "[]",
    "ray_data": "[]",
    "ray_surface_bounces": "[]", "ray_bottom_bounces": "[]",
    "eigenray_ray_indices": "[]",
    # 右栏图表与信号处理
    "eigen_delays": "[]", "eigen_amps": "[]",
    "ir_depths": "[]", "ir_delays": "[]", "ir_grid": "[]",
    "multipath_chart_src": "", "ir_heatmap_src": "",
    "dsp_chart_src": "", "dsp_stats": "信号处理：运行仿真后自动生成",
    # COMSOL 散射结果
    "scatter_angles": "[]", "scatter_pattern": "[]",
    "scatter_field": "[]", "scatter_field_r": "[]", "scatter_field_z": "[]",
    "scatter_field_nr": 0, "scatter_field_nz": 0,
    "scatter_rays": "[]", "scatter_ray_sizes": "[]",
    "scatter_polar_chart_src": "", "scatter_field_chart_src": "",
    "scatter_status": "", "error_msg": "",
}

def on_run():
    """
    点击「运行」按钮时触发的回调函数
    先清除上一轮仿真结果，再将当前界面上的所有参数打包成 JSON，
    通过 HTTP POST 发送给后端 /api/sim/run
    :return:
    """
    import requests
    # 解析 SSP 字符串为浮点数列表
    ssp_list = _parse_flat(state.ssp)

<<<<<<< HEAD
    payload = {"source": "bellhop_aubellhop",             # 指定使用 Bellhop 声学模型
=======
    payload = {"source": str(state.sim_source),       # 当前选择的仿真引擎
>>>>>>> e8eee2b (v6)
        "signal": {
            "frequency": float(state.frequency),
            "bandwidth": float(state.bandwidth),
            "duration": float(state.duration),
            "source_level": float(state.source_level),
            "waveform": str(state.waveform)
        },
        "channel": {
            "source_depth": float(state.source_depth),
            "receiver_depth": float(state.receiver_depth),
            "range": float(state.range),
            "bottom_depth": float(state.bottom_depth),
            "bearing": float(state.bearing),
            "ssp": ssp_list,
            "bottom_soundspeed": float(state.bottom_soundspeed),
            "bottom_density": float(state.bottom_density),
            "bottom_absorption": float(state.bottom_absorption),
            "min_angle": float(state.min_angle),
            "max_angle": float(state.max_angle),
            # ── Bellhop 扩展参数 (v2026-08) ──
            "nbeams": int(float(state.nbeams)) if float(state.nbeams) > 0 else 0,
            "soundspeed_interp": str(state.soundspeed_interp),
            "bottom_roughness": float(state.bottom_roughness),
            "bathymetry": _parse_flat(state.bathymetry),
            "depth_interp": str(state.depth_interp),
            "surface": _parse_flat(state.surface),
            "surface_interp": str(state.surface_interp),
            "tx_directionality": _parse_flat(state.tx_directionality)
        }
    }

    # COMSOL 散射模式附加参数（Bellhop 引擎不发送 scatter 块）
    if str(state.sim_source) == "comsol_scatter":
        payload["scatter"] = {
            "geometry_type": str(state.sc_geometry_type),
            "radius": float(state.sc_radius),
            "length": float(state.sc_length),
            "z_center": float(state.sc_z_center),
            "sound_speed": float(state.sc_sound_speed),
            "density": float(state.sc_density),
            "domain_radius": float(state.sc_domain_radius),
            "pml_thickness": float(state.sc_pml_thickness),
            "mesh_hmax": float(state.sc_mesh_hmax),
            "n_angles": int(state.sc_n_angles),
            "n_field_r": int(state.sc_n_field_r),
            "n_field_z": int(state.sc_n_field_z),
            "n_rays": int(state.sc_n_rays),
            "impedance": float(state.sc_impedance),
            "max_bounces": 1,
        }

    # ---- 清除上一轮仿真结果并立即刷新界面 ----
    state.update(_RESULT_RESET)
    state.result_view = "scatter" if str(state.sim_source) == "comsol_scatter" else "channel"
    state.sim_status = "running"        # 立即显示为正在运行
    state.flush()
    # 重绘 3D 场景：清除旧声线/TL，只保留海面、海底与声源/接收器
    update_scene(state)

    try:
        # 向后端发送仿真请求 (超时 5 秒)
        r = requests.post(f"{API_BASE_URL}/api/sim/run", json=payload, timeout=5)
    except Exception as e:
        state.sim_status = f"error: {e}"

    # 通知前端状态已变化 (触发 UI 更新)
    state.dirty("sim_status")
# 将回调注册到控制器，供按钮点击事件调用
ctrl.on_run = on_run

def on_dsp(**kwargs):
    """
    调用后端 /api/dsp/process 执行信号处理（匹配滤波/脉冲压缩），
    基于当前本征声线数据与波形参数，结果更新到 dsp_chart_src / dsp_stats。
    """
    import requests, json
    try:
        delays = json.loads(state.eigen_delays)
        amps = json.loads(state.eigen_amps)
    except Exception:
        delays, amps = [], []
    if not delays or len(delays) != len(amps):
        state.dsp_chart_src = ""
        state.dsp_stats = "暂无本征声线数据，请先运行仿真"
        state.flush()
        return
    payload = {
        "signal": {
            "frequency": float(state.frequency),
            "bandwidth": float(state.bandwidth),
            "duration": float(state.duration),
            "waveform": str(state.waveform),
        },
        "delays": delays,
        "amps": amps,
        "snr_db": str(state.dsp_snr).strip() or None,
    }
    try:
        r = requests.post(f"{API_BASE_URL}/api/dsp/process",
                          json=payload, timeout=30)
        r.raise_for_status()
        res = r.json()
        state.dsp_chart_src = res["chart"]
        state.dsp_stats = res["stats"]
    except Exception as e:
        state.dsp_stats = f"信号处理失败: {e}"
    state.flush()
ctrl.on_dsp = on_dsp

def on_dsp_zoom():
    """点击信号处理小图 → 打开大图弹窗"""
    state.dsp_dialog = True
    state.dirty("dsp_dialog")
ctrl.on_dsp_zoom = on_dsp_zoom

def on_dsp_close():
    """关闭信号处理大图弹窗"""
    state.dsp_dialog = False
    state.dirty("dsp_dialog")
ctrl.on_dsp_close = on_dsp_close

@state.change("env_file")
def on_env_upload(**kwargs):
    """
    上传 Bellhop .env 文件：解析后回填界面参数（不自动运行仿真，
    用户检查后可手动点击「运行仿真」）。
    """
    from frontend.parser import parse_env, apply_env_to_state, decode_upload_content
    files = kwargs.get("env_file") or kwargs.get("files")
    if not files:
        state.env_upload_msg = "未获取到上传文件"
        state.dirty("env_upload_msg")
        return
    # VFileInput 的 v_model 为文件对象列表；兼容单个 dict
    if isinstance(files, dict):
        files = [files]
    file_info = files[0] if files else None
    if not file_info:
        state.env_upload_msg = "未获取到上传文件"
        state.dirty("env_upload_msg")
        return

    name = file_info.get("name", "unknown")
    # trame 上传的 content 通常为 base64 编码字符串，防御性解码
    text = decode_upload_content(file_info.get("content", ""))

    if not text or not text.strip():
        state.env_upload_msg = f"⚠️ 文件 {name} 为空或无法读取"
        state.dirty("env_upload_msg")
        return

    parsed = parse_env(text)
    msg = apply_env_to_state(state, parsed)
    state.env_upload_msg = f"文件 {name}：{msg}"
    state.flush()
    # 场景刷新（水深/距离/源深等变化影响海面海底平面与标记位置）
    update_scene(state)
ctrl.on_env_upload = on_env_upload

def _handle_profile_upload(state, key, msg_key, files):
    """地形/海面剖面上传：解析文件并回填 state.<key>，返回是否成功"""
    from frontend.parser import load_profile_upload
    vals, msg = load_profile_upload(files)
    if msg:
        setattr(state, msg_key, msg)
    if vals:
        setattr(state, key, ",".join(f"{v:g}" for v in vals))
    state.flush()
    update_scene(state)                          # 刷新 3D 地形/海面折线
    return bool(vals)

@state.change("bathymetry_file")
def on_bathymetry_upload(**kwargs):
    _handle_profile_upload(state, "bathymetry", "bathymetry_upload_msg",
                           kwargs.get("bathymetry_file"))

@state.change("surface_file")
def on_surface_upload(**kwargs):
    _handle_profile_upload(state, "surface", "surface_upload_msg",
                           kwargs.get("surface_file"))

def on_data_update(data: dict):
    """
    当 Redis 订阅收到后端发布的结果数据时，本函数被调用
    更新状态中的传播损失、射线、特征声线等数据，并触发生成图表和更新 3D 场景
    :param data: 后端返回的完整结果字典
    :return:
    """
    import json
    # # 更新各类数据 (如果字段存在)
    # if "tl" in data: state.tl_data = json.dumps(data["tl"])
    # if "range_grid" in data: state.tl_x = json.dumps(data["range_grid"])
    #
    # # 2D TL 场 (新字段)
    # if "depth_grid" in data: state.depth_grid = json.dumps(data["depth_grid"])
    # if "tl_2d" in data: state.tl_2d = json.dumps(data["tl_2d"])
    #
    # # 本征声线 (限制数量避免前端卡顿)
    # if "eigenray_delays" in data:
    #     delays = data["eigenray_delays"]
    #     state.eigen_delays = json.dumps(delays)
    # if "eigenray_amps" in data:
    #     amps = data["eigenray_amps"]
    #     state.eigen_amps = json.dumps(amps)
    #
    # if "rays" in data: state.ray_data = json.dumps(data["rays"])
    #
    # # 更新仿真状态为完成
    # state.sim_status = "done"
    #
    # # 根据最新数据生成 SSP 和多径到达的静态图表 (Base64 PNG)
    # state.ssp_chart_src = build_ssp_chart_src(state)
    # state.multipath_chart_src = build_multipath_chart_src(state)
    #
    # # 一次性标记所有变更的状态为脏，触发前端重新渲染
    # # sim_status 变化会触发 on_sim_status_change 在主线程更新 3D 场景
    # # state.dirty("tl_data|tl_x|depth_grid|tl_2d|ray_data|eigen_delays|eigen_amps|sim_status|ssp_chart_src|multipath_chart_src")
    # update_scene(state)

    src = data.get("source", "bellhop_arlpy")

    # ── COMSOL 散射结果分支 ──────────────────────────────────
    if src == "comsol_scatter":
        pat = data.get("scatter_pattern", []) or []
        err = str(data.get("error", "") or "")
        if err:
            status_text = f"散射计算失败：{err}"
        else:
            status_text = (
                f"场网格 {int(data.get('scatter_field_nr', 0) or 0)}×"
                f"{int(data.get('scatter_field_nz', 0) or 0)}，"
                f"指向性 {len(data.get('scatter_angles', []) or [])} 点"
            )
            if pat:
                # 指向性列表为 0..180 再镜像 179..1；180° 位于前半段末尾
                n_half = (len(pat) + 2) // 2
                back_idx = min(n_half - 1, len(pat) - 1)
                try:
                    status_text += (
                        f"；TS(0°)={float(pat[0]):.1f} dB，"
                        f"TS(180°)={float(pat[back_idx]):.1f} dB"
                    )
                except Exception:
                    pass

        updates = {
            "scatter_angles": json.dumps(data.get("scatter_angles", []) or []),
            "scatter_pattern": json.dumps(pat),
            "scatter_field": json.dumps(data.get("scatter_field", []) or []),
            "scatter_field_r": json.dumps(data.get("scatter_field_r", []) or []),
            "scatter_field_z": json.dumps(data.get("scatter_field_z", []) or []),
            "scatter_field_nr": int(data.get("scatter_field_nr", 0) or 0),
            "scatter_field_nz": int(data.get("scatter_field_nz", 0) or 0),
            "scatter_rays": json.dumps(data.get("scatter_rays", []) or []),
            "scatter_ray_sizes": json.dumps(data.get("scatter_ray_sizes", []) or []),
            "error_msg": err,
            "scatter_status": status_text,
            "result_view": "scatter",
            "sim_source": "comsol_scatter",
            "sim_status": f"error: {err}" if err else "done",
        }
        state.update(updates)
        fig = {
            "scatter_polar_chart_src": build_scatter_polar_chart_src(state),
            "scatter_field_chart_src": build_scatter_field_chart_src(state),
        }
        state.update(fig)
        state.flush()
        update_scene(state)
        return  # COMSOL 结果没有本征声线，不触发 DSP

    # 构建要更新的字段字典
    updates = {}

    # 条件添加各数据字段
    if "tl" in data:
        updates["tl_data"] = json.dumps(data["tl"])
    if "range_grid" in data:
        updates["tl_x"] = json.dumps(data["range_grid"])
    if "depth_grid" in data:
        updates["depth_grid"] = json.dumps(data["depth_grid"])
    if "tl_2d" in data:
        updates["tl_2d"] = json.dumps(data["tl_2d"])
    if "tl_2d_coherent" in data and data["tl_2d_coherent"]:
        updates["tl_2d_coherent"] = json.dumps(data["tl_2d_coherent"])
    if "eigenray_delays" in data:
        updates["eigen_delays"] = json.dumps(data["eigenray_delays"])
    if "eigenray_amps" in data:
        updates["eigen_amps"] = json.dumps(data["eigenray_amps"])
    if "ray_surface_bounces" in data and data["ray_surface_bounces"]:
        updates["ray_surface_bounces"] = json.dumps(data["ray_surface_bounces"])
    if "ray_bottom_bounces" in data and data["ray_bottom_bounces"]:
        updates["ray_bottom_bounces"] = json.dumps(data["ray_bottom_bounces"])
    if "eigenray_ray_indices" in data and data["eigenray_ray_indices"]:
        updates["eigenray_ray_indices"] = json.dumps(data["eigenray_ray_indices"])

    # debug
    # print(f"[App] data arrived: rays_len={len(data.get('rays', []))} "
    #       f"eigen_len={len(data.get('eigenray_delays', []))}")
    if "rays" in data:
        updates["ray_data"] = json.dumps(data["rays"])
    if "ir_depths" in data and data["ir_depths"]:
        updates["ir_depths"] = json.dumps(data["ir_depths"])
    if "ir_delays" in data and data["ir_delays"]:
        updates["ir_delays"] = json.dumps(data["ir_delays"])
    if "ir_grid" in data and data["ir_grid"]:
        updates["ir_grid"] = json.dumps(data["ir_grid"])

    # 固定更新仿真状态
    updates["sim_status"] = "done"
    updates["result_view"] = "channel"
    updates["error_msg"] = str(data.get("error", "") or "")
    if src in ("bellhop_arlpy", "bellhop_aubellhop"):
        updates["sim_source"] = src

    state.update(updates)
    fig = {}
    # 生成图表（注意：这些函数内部可能需要读取当前的 state 值，因此应在 update 之前调用）
    fig["ssp_chart_src"] = build_ssp_chart_src(state)
    fig["multipath_chart_src"] = build_multipath_chart_src(state)
    fig["ir_heatmap_src"] = build_ir_heatmap_chart_src(state)

    # 一次性批量更新所有字段，自动标记脏
    state.update(fig)
    state.flush()
    # 更新 3D 场景（需确保其内部不再修改 ssp_chart_src 等字段，否则会覆盖）
    update_scene(state)
    # 自动触发信号处理（匹配滤波），基于新到的本征声线数据
    on_dsp()
ctrl.on_data_update = on_data_update        # 注册到控制器，供 Redis 订阅模块调用


# ── 布局 ──
with VAppLayout(server, full_height=True) as layout:
    # 顶栏
    with vuetify.VAppBar(color="primary", dense=True, dark=True,):
        vuetify.VToolbarTitle("🌊 水下声学仿真平台", classes="ml-4")

    # 主区域 (占据剩余空间)
    with vuetify.VMain(style="height: calc(100vh - 64px); overflow: hidden;", classes=""):
        with vuetify.VContainer(fluid=True, classes="pa-0",style="height: 100%; overflow: hidden;"):
            with vuetify.VRow(classes="fill-height" ,style="height:100%; margin:0;"):
                # 左栏 (3/12) : 信号与控制面板 (内部滚动)
                with vuetify.VCol(cols=3, id="col-left", classes="pa-2", style="height: 100%; overflow-y:auto;"):
                    build_signal_panel(state, ctrl)
                # 中栏 (6/12) : 3D/2D 场景可视化 (禁止滚动)
                with vuetify.VCol(cols=6, classes="pa-2", style="overflow:hidden;"):
                    build_scene(state, ctrl)

                # 右栏 (3/12) : 图表显示 (内部滚动)
                with vuetify.VCol(cols=3, classes="pa-2", style="height: 100%; overflow-y:auto; "):
                    # ── Bellhop 信道结果 ──
                    with html.Div(v_if="sim_source !== 'comsol_scatter'"):
                        html.H3("信道响应", classes="text-h6 mb-2")
                        vuetify.VDivider(classes="mb-2")
                        html.Div("声速剖面", classes="text-body-2 mb-1")
                        # 使用 v-bind:src 绑定到 state.ssp_chart_src，动态显示图片
                        html.Img(v_bind_src=("ssp_chart_src", ""), style="width:100%;max-height:200px;")
                        html.Div("多径到达", classes="text-body-2 mt-3 mb-1")
                        html.Img(v_bind_src=("multipath_chart_src", ""), style="width:100%;max-height:150px;")
                        html.Div("冲激响应热力图", classes="text-body-2 mt-3 mb-1")
                        html.Img(v_bind_src=("ir_heatmap_src", ""), style="width:100%;max-height:280px;")
                        html.Div("信号处理 (匹配滤波)", classes="text-body-2 mt-3 mb-1")
                        html.Img(
                            v_bind_src=("dsp_chart_src", ""),
                            style="width:100%; cursor:zoom-in;",
                            click=ctrl.on_dsp_zoom,
                        )
                        html.Div(
                            "{{ dsp_stats }}",
                            classes="text-caption grey--text mb-2",
                            style="white-space: pre-line;"
                        )

                    # ── COMSOL 散射结果 ──
                    with html.Div(v_if="sim_source === 'comsol_scatter'"):
                        html.H3("散射响应", classes="text-h6 mb-2")
                        vuetify.VDivider(classes="mb-2")
                        html.Div("散射指向性 / 目标强度 (TS)", classes="text-body-2 mb-1")
                        html.Img(v_bind_src=("scatter_polar_chart_src", ""),
                                 style="width:100%;max-height:340px;")
                        html.Div("散射声压场 |p_sc|", classes="text-body-2 mt-3 mb-1")
                        html.Img(v_bind_src=("scatter_field_chart_src", ""),
                                 style="width:100%;max-height:380px;")
                        html.Div("{{ scatter_status }}",
                                 classes="text-caption grey--text mb-2",
                                 style="white-space: pre-line;")
                    # 信号处理大图弹窗：点击小图打开，点击遮罩或「关闭」退出
                    with vuetify.VDialog(
                        v_model=("dsp_dialog", False),
                        max_width="90%",
                        scrollable=True,
                    ):
                        with vuetify.VCard():
                            with vuetify.VCardTitle(
                                "信号处理 (匹配滤波)",
                                classes="text-h6"
                            ):
                                pass
                            html.Img(
                                v_bind_src=("dsp_chart_src", ""),
                                style="width:100%;",
                            )
                            with vuetify.VCardActions():
                                vuetify.VBtn(
                                    "关闭",
                                    click=ctrl.on_dsp_close,
                                    color="primary",
                                    text=True,
                                )



# 启动 Redis 订阅线程，监听后端结果，收到数据后调用 ctrl.on_data_update
start_redis_subscriber(server)

# 启动 Trame 开发服务器 (默认监听 8080 端口)
if __name__ == "__main__":
    server.start(port=int(os.getenv("FRONTEND_PORT", "8080")))
