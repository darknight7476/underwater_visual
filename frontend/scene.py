"""
PyVista 3D 全空间渲染

本模块负责构建和更新水下声学仿真的 3D 场景可视化。
利用 PyVista (基于 VTK) 进行离线渲染，并通过 Trame 的 VtkRemoteView
将渲染窗口实时推送到前端 Web 界面。
包含：海底表面、声源/接收器标记、射线路径、传播损失 (TL) 云图。
"""
import gc
import json
import math
import numpy as np
import pyvista as pv
from trame.widgets.vtk import VtkRemoteView

# 全局状态：PyVista 绘图器、远程视图对象、初始化标志
_PLOTTER = None
_VIEW = None
_INIT = False

def _state_profile(state, key):
    """
    解析 state.<key> 字符串 (逗号分隔的数值对) -> Nx2 np.ndarray
    空或非法输入返回 None (供海底地形 / 海面剖面折线绘制使用)
    """
    txt = str(getattr(state, key, "") or "")
    try:
        vals = [float(x) for x in txt.split(",") if x.strip()]
        if len(vals) < 4 or len(vals) % 2 != 0:
            return None
        return np.array(vals, dtype=float).reshape(-1, 2)
    except Exception:
        return None

def get_plotter():
    """
    获取或创建 PyVista 绘图器 (单例模式)。
    在第一次调用时创建离屏渲染器，设置背景色和窗口尺寸。
    """

    global _PLOTTER
    if _PLOTTER is None:
        _PLOTTER = pv.Plotter(off_screen=True, window_size=[800, 600])
        _PLOTTER.background_color = "#1a1a2e"            # 深蓝色背景

    return _PLOTTER

def build_scene(state, ctrl):
    """
    构建初始场景，用于 Trame 的界面布局。
    在第一次调用时执行基础初始化（清空场景、添加坐标轴、添加海面和海底平面），
    并返回一个 VtkRemoteView 实例，供前端挂载。

    :param state: Trame 状态对象
    :param ctrl: Trame 控制器对象（未直接使用，但保留接口）
    :return: VtkRemoteView 对象
    """

    global _VIEW, _INIT

    pl = get_plotter()

    if not _INIT:
        pl.clear()
        pl.show_axes()          # 显示坐标轴

        # 读取仿真参数，用于确定场景范围
        max_r = float(getattr(state, "range", 10000.0))
        btm = float(getattr(state, "bottom_depth", 200.0))

        # 平面半宽，根据距离自适应
        sz = max_r * 0.15

        # 添加海面（浅蓝色半透明）和海底（深绿色半透明）
        for pos, col, op in [(0, "#87ceeb", 0.15), (-btm, "#4a6741", 0.4)]:
            # 创建一个矩形平面，中心在 (max_r/2, 0, pos)，大小为 max_r x (sz*2)
            # direction=(0,0,1) 表示平面法线沿 Z 轴（水平面）
            surf = pv.Plane(center=(max_r/2, 0, pos), i_size=max_r, j_size=sz*2, direction=(0, 0, 1))

            pl.add_mesh(surf, color=col, opacity=op, pickable=False)
        # 设置初始相机视角（只在第一次创建时生效，后续更新不重置）
        pl.camera_position = [
            (max_r*1.5, max_r*1.2, btm*0.5),       # 位置 (x, y, z)
            (max_r/2, 0, -btm/2),                  # 焦点 (场景中心)
            (0, 0, 1)                              # 上方向 (Z 轴向上)
        ]
        _INIT = True


    # 创建 VtkRemoteView，将渲染窗口与前端 Web 视图关联
    if _VIEW is None:
        _VIEW = VtkRemoteView(pl.ren_win)
    return _VIEW

def update_scene(state):
    """
    当仿真结果更新时，重新绘制整个场景。
    清除所有已有对象，重新添加背景平面、声源/接收器标记、射线轨迹和传播损失云图。

    :param state: Trame 状态对象，包含所有仿真数据和参数
    """

    global _VIEW
    pl = get_plotter()

    # 清空所有绘制的对象 (包括之前添加的网格)
    pl.renderer.RemoveAllViewProps()
    pl.clear()          # 清空所有网格和演员
    gc.collect()
    pl.show_axes()      # 重新显示坐标轴

    # 读取当前参数
    max_r = float(getattr(state, "range", 1000.0))
    btm = float(getattr(state, "bottom_depth", 200.0))
    src_d = float(getattr(state, "source_depth", 50.0))
    rcv_d = float(getattr(state, "receiver_depth", 80.0))
    bearing = float(getattr(state, "bearing", 0.0))
    tl_list = json.loads(state.tl_data) if state.tl_data and state.tl_data != "[]" else []

    # ----- 1. 添加海面和海底平面 -----
    br = math.radians(bearing)
    for zpos, col, op in [(0, "#87ceeb", 0.15), (-btm, "#4a6741", 0.4)]:
        surf = pv.Plane(center=(0, 0, zpos), i_size=max_r * 2, j_size=max_r * 2, direction=(0, 0, 1))
        pl.add_mesh(surf, color=col, opacity=op, pickable=False)

    # ----- 1.5 海底地形 / 海面剖面折线 (非空时绘制, 沿 bearing 方向) -----
    def _profile_line(arr, z_of):
        pts = np.column_stack([arr[:, 0] * math.cos(br),
                               arr[:, 0] * math.sin(br),
                               [z_of(h) for h in arr[:, 1]]])
        return pv.lines_from_points(pts)

    bathy = _state_profile(state, "bathymetry")
    if bathy is not None:
        pl.add_mesh(_profile_line(bathy, lambda d: -d),   # 海底深度 -> z 向下
                    color="#4a6741", line_width=2.5, pickable=False)
    surf_p = _state_profile(state, "surface")
    if surf_p is not None:
        pl.add_mesh(_profile_line(surf_p, lambda h: h),   # 海面高度正值向上
                    color="#87ceeb", line_width=2.5, pickable=False)

    # ----- 2. 声源标记 (红色球体 + 标签) -----
    sc = [0, 0, -src_d]         # 假设声源在 X=0, Y=0 位置
    pl.add_mesh(pv.Sphere(center=sc, radius=10), color="#ff1744", pickable=False)
    sl = pv.PolyData(sc)        # 创建点数据用于标签
    sl["l"] = ["Src"]           # 添加标签文本
    pl.add_point_labels(sl, "l", point_size=0, font_size=11, text_color="#ff1744", shape=None, pickable=False)

    # ----- 3. 接收器标记 (蓝色球体 + 标签) -----
    br = math.radians(bearing)
    rc = [max_r * math.cos(br), max_r * math.sin(br), -rcv_d]
    pl.add_mesh(pv.Sphere(center=rc, radius=10), color="#2979ff", pickable=False)
    rl = pv.PolyData(rc)
    rl["l"] = ["Rcv"]
    pl.add_point_labels(rl, "l", point_size=0, font_size=11, text_color="#2979ff", shape=None, pickable=False)


    # ----- 4. 射线路径 (按传播损失透明化) -----
    ray_mode = getattr(state, "ray_mode", "all")
    if ray_mode != "off" and hasattr(state, "ray_data") and state.ray_data and state.ray_data != "[]":
        try:
            raw = json.loads(state.ray_data)
            if len(raw) >= 3:
                pts = np.array(raw, dtype=float).reshape(-1, 3)

                # 加载 TL 网格用于插值（与显示的 TL 类型一致）
                tl_grid = rng_arr = depth_arr = None
                tl_mode = getattr(state, "tl_mode", "incoherent")
                tl_key = "tl_2d_coherent" if (tl_mode == "coherent" and hasattr(state, "tl_2d_coherent")
                           and state.tl_2d_coherent and state.tl_2d_coherent != "[]") else "tl_2d"
                tl_src = getattr(state, tl_key, "[]")
                if (tl_src != "[]"
                        and hasattr(state, "depth_grid") and state.depth_grid and state.depth_grid != "[]"
                        and hasattr(state, "tl_x") and state.tl_x and state.tl_x != "[]"):
                    try:
                        tlg = np.array(json.loads(tl_src), dtype=float)
                        da = np.array(json.loads(state.depth_grid), dtype=float)
                        ra = np.array(json.loads(state.tl_x), dtype=float)
                        if len(da) > 0 and len(ra) > 0 and tlg.size == len(da) * len(ra):
                            tl_grid = tlg.reshape(len(da), len(ra))
                            rng_arr = ra
                            depth_arr = da
                    except Exception:
                        pass

                # 检测声线分界：每条声线起点在原点附近（< 5m）
                # 注意：同一射线的连续若干点可能都在 5m 内，要去重只保留每组的第 1 个
                origin_dist = np.sqrt(pts[:, 0]**2 + pts[:, 1]**2)
                near_origin = np.where(origin_dist < 5.0)[0]
                if len(near_origin) == 0:
                    ray_start_idx = np.array([0])
                else:
                    # 只保留每组连续点中的第 1 个
                    runs = [near_origin[0]]
                    for i in range(1, len(near_origin)):
                        if near_origin[i] > near_origin[i - 1] + 1:
                            runs.append(near_origin[i])
                    ray_start_idx = np.array(runs)

                # --- Ray parameter filter (surface / bottom bounces) ----------
                filter_rays_enabled = getattr(state, "filter_rays_enabled", False)
                show_ray_mask = None  # None = show all
                if filter_rays_enabled:
                    try:
                        ray_surf = json.loads(state.ray_surface_bounces) \
                            if getattr(state, "ray_surface_bounces", None) \
                               and state.ray_surface_bounces != "[]" else []
                        ray_bot = json.loads(state.ray_bottom_bounces) \
                            if getattr(state, "ray_bottom_bounces", None) \
                               and state.ray_bottom_bounces != "[]" else []

                        if len(ray_surf) == len(ray_start_idx) == len(ray_bot):
                            filter_surf_max = float(
                                getattr(state, "filter_surface_bounces_max", 2))
                            filter_bot_max = float(
                                getattr(state, "filter_bottom_bounces_max", 2))

                            show_ray_mask = []
                            for i in range(len(ray_surf)):
                                s = ray_surf[i] if i < len(ray_surf) else 0
                                b = ray_bot[i] if i < len(ray_bot) else 0
                                if s > filter_surf_max:
                                    show_ray_mask.append(False)
                                elif b > filter_bot_max:
                                    show_ray_mask.append(False)
                                else:
                                    show_ray_mask.append(True)

                            n_shown = sum(show_ray_mask)
                            n_hidden = len(show_ray_mask) - n_shown
                            # debug
                            # print(f"[Scene] filter: {n_shown} shown, {n_hidden} hidden "
                            #       f"(surf<={filter_surf_max}, bot<={filter_bot_max})")
                    except Exception as e:
                        print(f"[Scene] filter error: {e}")

                # --- Eigenray mode: use pre-computed ray indices from backend ---
                if ray_mode == "eigen":
                    try:
                        eigen_indices = json.loads(state.eigenray_ray_indices) \
                            if getattr(state, "eigenray_ray_indices", None) \
                               and state.eigenray_ray_indices != "[]" else []
                        if eigen_indices and len(ray_start_idx) > 0:
                            eigen_set = set(eigen_indices)
                            eigen_mask = [i in eigen_set for i in range(len(ray_start_idx))]
                            # combine with existing filter mask
                            if show_ray_mask is not None:
                                show_ray_mask = [
                                    show_ray_mask[i] and eigen_mask[i]
                                    for i in range(len(show_ray_mask))]
                            else:
                                show_ray_mask = eigen_mask
                            # print(f"[Scene] eigen mode: {len(eigen_indices)} ray groups match "
                            #       f"({sum(eigen_mask)} shown, {len(ray_start_idx)} total)")
                    except Exception as e:
                        print(f"[Scene] eigenray filter error: {e}")

                # 分批处理声线（每批最多 30 条），避免单帧开销过大
                RAY_BATCH = 3000
                for batch_start in range(0, len(ray_start_idx), RAY_BATCH):
                    batch_end = min(batch_start + RAY_BATCH, len(ray_start_idx))
                    for ri in range(batch_start, batch_end):
                        # 声线筛选：跳过不符合条件的射线
                        if show_ray_mask is not None and not show_ray_mask[ri]:
                            continue
                        si = ray_start_idx[ri]
                        ei = ray_start_idx[ri + 1] if ri + 1 < len(ray_start_idx) else len(pts)
                        seg = pts[si:ei]
                        if len(seg) < 2:
                            continue

                        ranges = np.sqrt(seg[:, 0]**2 + seg[:, 1]**2)
                        depths = -seg[:, 2]  # z up → positive depth down

                        if tl_grid is not None and ranges[-1] <= rng_arr[-1]:
                            # 最近邻插值 TL
                            ir = np.clip(np.searchsorted(rng_arr, ranges), 0, len(rng_arr) - 1)
                            iz = np.clip(np.searchsorted(depth_arr, depths), 0, len(depth_arr) - 1)
                            tl_vals = tl_grid[iz, ir]
                            tl_vals = np.clip(tl_vals, 0, 120)

                            # RGBA: 透明度随 TL 升高而降低
                            alpha = np.clip(1.0 - tl_vals / 120.0, 0.0, 1.0)
                            rgba = np.zeros((len(seg), 4), dtype=float)
                            rgba[:, 0] = 0.1 * alpha
                            rgba[:, 1] = alpha            # 绿色主通道
                            rgba[:, 2] = 0.2 * alpha
                            rgba[:, 3] = np.maximum(alpha, 0.05)  # 不完全消失

                            line = pv.lines_from_points(seg)
                            line["RGBA"] = rgba
                            pl.add_mesh(line, scalars="RGBA", rgba=True,
                                        line_width=0.8, pickable=False)
                        else:
                            # 无 TL 数据时统一半透明绿色
                            line = pv.lines_from_points(seg)
                            pl.add_mesh(line, color="#00ff88", line_width=0.6,
                                        opacity=0.25, pickable=False)

        except Exception as e:
            print(f"[Scene] ray error: {e}")

    # ----- 5. 传播损失 (TL) 云图 -----
    tl_mode = getattr(state, "tl_mode", "incoherent")
    if tl_mode != "off":
        # 优先使用 2D TL (depth_grid + tl_2d), 回退到 1D (tl_x + tl_data)
        tl_ok = False
        if (hasattr(state, "tl_2d") and state.tl_2d and state.tl_2d != "[]"
                and hasattr(state, "depth_grid") and state.depth_grid and state.depth_grid != "[]"):
            try:
                # 根据 tl_mode 选择相干/非相干 TL
                if tl_mode == "coherent" and hasattr(state, "tl_2d_coherent") and state.tl_2d_coherent and state.tl_2d_coherent != "[]":
                    tl_2d = np.array(json.loads(state.tl_2d_coherent), dtype=float)
                else:
                    tl_2d = np.array(json.loads(state.tl_2d), dtype=float)
                depth_arr = np.array(json.loads(state.depth_grid), dtype=float)
                rng_arr = np.array(json.loads(state.tl_x), dtype=float) if (state.tl_x and state.tl_x != "[]") else np.array([])
                if len(depth_arr) > 0 and len(rng_arr) > 0 and tl_2d.size == len(depth_arr) * len(rng_arr):
                    nz, nx = len(depth_arr), len(rng_arr)
                    tl_2d = tl_2d.reshape(nz, nx)
                    br = math.radians(bearing)
                    X, Z = np.meshgrid(rng_arr, -depth_arr)
                    # 按方位角旋转 TL 切片
                    Xr = X * math.cos(br)
                    Yr = X * math.sin(br)
                    grid = pv.StructuredGrid(Xr, Yr, Z)
                    grid["TL (dB)"] = tl_2d.ravel(order="F")
                    pl.add_mesh(grid, scalars="TL (dB)", cmap="jet",
                                opacity=0.3, show_scalar_bar=True, pickable=False)
                    tl_ok = True
            except Exception as e:
                print(f"[Scene] TL 2D error: {e}")

        # 回退: 1D TL 沿深度平铺 (旧格式兼容)
        if not tl_ok and hasattr(state, "tl_x") and state.tl_x and state.tl_x != "[]" and len(tl_list) > 0:
            try:
                x = np.array(json.loads(state.tl_x))
                y = np.linspace(0, btm, 20)
                X, Z = np.meshgrid(x, -y)
                grid = pv.StructuredGrid(X, np.zeros_like(X), Z)
                grid["TL (dB)"] = np.tile(np.array(tl_list), (20, 1)).ravel(order="F")
                pl.add_mesh(grid, scalars="TL (dB)", cmap="jet", opacity=0.3, show_scalar_bar=True, pickable=False)
            except Exception as e:
                print(f"[Scene] TL 1D error: {e}")

    # 触发本地渲染
    pl.render()
    if _VIEW is not None:
        _VIEW.update()