"""
信号参数 + 信道参数编辑面板

本模块定义左侧控制面板的 UI 布局：
- 求解器选择（Bellhop / COMSOL 散射）与公共运行按钮
- Bellhop 参数：信号、信道、SSP、海底/海面、射线、指向性、DSP、3D 显示
- COMSOL 散射参数：频率、几何、介质、计算域/PML/网格、采样与声线

所有输入控件通过 v-model 双向绑定到 Trame 的 state 对象。
"""

from trame.widgets import vuetify, html

def build_signal_panel(state, ctrl):
    """
    构建左侧控制面板。

    :param state: Trame 状态对象，存储所有参数和界面状态
    :param ctrl: Trame 控制器对象，用于绑定按钮点击事件
    :return: 包含所有卡片的根容器
    """

    # 初始化 VSelect 的选项列表（只在首次调用时执行）
    state.waveform_items = ["CW", "LFM", "HFM"]
    state.soundspeed_interp_items = ["linear", "spline"]
    state.depth_interp_items = ["linear", "curvilinear"]
    state.surface_interp_items = ["linear", "curvilinear"]
    state.sim_source_items = ["bellhop_arlpy", "comsol_scatter"]
    state.sc_geometry_items = ["sphere", "cylinder", "capsule"]

    with html.Div() as root:
        # ── 公共：求解器选择 + 运行按钮 ──────────────────────────
        with vuetify.VCard(classes="pa-4 mb-2"):
            vuetify.VCardTitle("求解器", classes="text-h6")

            vuetify.VSelect(
                label="仿真引擎",
                v_model=("sim_source", "bellhop_arlpy"),
                items=("sim_source_items", []),
                dense=True,
                classes="mb-3",
            )

            vuetify.VBtn(
                "运行仿真",
                click=ctrl.on_run,
                color="primary",
                block=True,
                classes="mb-2",
            )
            html.Div(
                "{{ '状态：' + sim_status }}",
                classes="text-caption text-center grey--text",
            )

        # ── Bellhop 参数 ─────────────────────────────────────────
        with vuetify.VCard(
            v_if="sim_source !== 'comsol_scatter'",
            classes="pa-4 mb-2",
        ):
            # ---- 导入 Bellhop .env 文件 ----
            vuetify.VCardTitle("导入 Bellhop .env", classes="text-h6")
            vuetify.VFileInput(
                label="上传 .env 文件",
                v_model=("env_file", []),
                accept=".env,.txt",
                dense=True,
                classes="mb-2",
            )
            html.Div(
                "{{ env_upload_msg }}",
                classes="text-caption mb-3",
                style="white-space: pre-line; color: #66bb6a;",
            )

            # ---- 信号参数区域 ----
            vuetify.VCardTitle("信号参数", classes="text-h6")
            vuetify.VTextField(
                label="频率 (Hz)",
                v_model=("frequency", 3000),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="带宽 (Hz)",
                v_model=("bandwidth", 500),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="脉宽 (s)",
                v_model=("duration", 0.1),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="源级 (dB)",
                v_model=("source_level", 180),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VSelect(
                label="波形类型",
                v_model=("waveform", "CW"),
                items=("waveform_items", []),
                dense=True,
                classes="mb-3",
            )

            # ---- 信道参数区域 ----
            vuetify.VCardTitle("信道参数", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="声源深度 (m)",
                v_model=("source_depth", 50),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="接收深度 (m)",
                v_model=("receiver_depth", 80),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="传播距离 (m)",
                v_model=("range", 10000),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="方位角 (°)",
                v_model=("bearing", 0),
                type="number",
                dense=True,
                classes="mb-2",
            )

            # ---- 声速剖面区域 ----
            vuetify.VCardTitle("声速剖面", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="SSP (depth,speed,...)",
                v_model=("ssp", "0,1540,50,1525,100,1520,200,1500"),
                dense=True,
                classes="mb-2",
            )
            vuetify.VSelect(
                label="SSP 插值方式",
                v_model=("soundspeed_interp", "linear"),
                items=("soundspeed_interp_items", []),
                dense=True,
                classes="mb-3",
            )

            # ---- 海底与地形区域 ----
            vuetify.VCardTitle("海底", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="水深 (m)",
                v_model=("bottom_depth", 200),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VFileInput(
                label="海底地形文件",
                v_model=("bathymetry_file", []),
                accept=".bty,.ati,.txt,.csv",
                dense=True,
                classes="mb-2",
                hint="非空时覆盖平海底",
            )
            html.Div(
                "{{ bathymetry_upload_msg }}",
                classes="text-caption mb-2",
                style="white-space: pre-line; color: #66bb6a;",
            )
            vuetify.VSelect(
                label="地形插值",
                v_model=("depth_interp", "linear"),
                items=("depth_interp_items", []),
                dense=True,
                classes="mb-2",
                disabled=("!bathymetry",),
            )
            vuetify.VTextField(
                label="海底声速 (m/s)",
                v_model=("bottom_soundspeed", 1600),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="海底密度 (kg/m³)",
                v_model=("bottom_density", 1600),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="海底吸收 (dB/λ)",
                v_model=("bottom_absorption", 0.1),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="海底粗糙度 (m rms)",
                v_model=("bottom_roughness", 0.0),
                type="number",
                step="0.1",
                dense=True,
                classes="mb-2",
            )

            # ---- 海面边界区域 ----
            vuetify.VCardTitle("海面", classes="text-h6 mt-2")
            vuetify.VFileInput(
                label="海面剖面文件",
                v_model=("surface_file", []),
                accept=".bty,.ati,.txt,.csv",
                dense=True,
                classes="mb-2",
                hint="非空时覆盖平海面",
            )
            html.Div(
                "{{ surface_upload_msg }}",
                classes="text-caption mb-3",
                style="white-space: pre-line; color: #66bb6a;",
            )
            vuetify.VSelect(
                label="海面插值",
                v_model=("surface_interp", "linear"),
                items=("surface_interp_items", []),
                dense=True,
                classes="mb-3",
                disabled=("!surface",),
            )

            # ---- 射线参数区域 ----
            vuetify.VCardTitle("射线参数", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="最小发射角 (°)",
                v_model=("min_angle", -20),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="最大发射角 (°)",
                v_model=("max_angle", 20),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="波束数 (0=自动)",
                v_model=("nbeams", 0),
                type="number",
                dense=True,
                classes="mb-2",
            )

            # ---- 声源指向性区域 ----
            vuetify.VCardTitle("声源指向性", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="指向性 (angle,dB,...)",
                v_model=("tx_directionality", ""),
                dense=True,
                classes="mb-2",
                placeholder="-10,-6,0,0,10,-6（空=全向）",
                hint="发射角与相对声源级 (dB)",
            )

            # ---- 信号处理区域 ----
            vuetify.VCardTitle("信号处理", classes="text-h6 mt-2")
            vuetify.VTextField(
                label="AWGN SNR (dB，空=无噪声)",
                v_model=("dsp_snr", ""),
                type="number",
                dense=True,
                classes="mb-2",
                placeholder="如 10（相对最强路径）",
            )
            vuetify.VBtn(
                "信号处理分析",
                click=ctrl.on_dsp,
                color="secondary",
                block=True,
                classes="mb-2",
            )

            # ---- 3D 显示选项 ----
            vuetify.VCardTitle("3D 显示选项", classes="text-h6 mt-2")
            with vuetify.VRadioGroup(
                label="声线 (Rays)",
                v_model=("ray_mode", "all"),
                dense=True,
                classes="mb-3",
                color="primary",
            ):
                vuetify.VRadio(label="关闭", value="off")
                vuetify.VRadio(label="全部声线", value="all")
                vuetify.VRadio(label="本征声线", value="eigen")

            with vuetify.VRadioGroup(
                label="传播损失 (TL)",
                v_model=("tl_mode", "incoherent"),
                dense=True,
                classes="mb-3",
                color="primary",
            ):
                vuetify.VRadio(label="关闭", value="off")
                vuetify.VRadio(label="非相干", value="incoherent")
                vuetify.VRadio(label="相干 (干涉条纹)", value="coherent")

            # ---- 声线参数筛选器 ----
            vuetify.VCardTitle("声线参数筛选", classes="text-h6 mt-2")
            vuetify.VSwitch(
                label="启用筛选",
                v_model=("filter_rays_enabled", False),
                dense=True,
                classes="mb-2",
                color="primary",
            )
            vuetify.VTextField(
                label="海面反射 ≤ 次数",
                v_model=("filter_surface_bounces_max", 2),
                type="number",
                dense=True,
                classes="mb-2",
                disabled=("!filter_rays_enabled",),
            )
            vuetify.VTextField(
                label="海底反射 ≤ 次数",
                v_model=("filter_bottom_bounces_max", 2),
                type="number",
                dense=True,
                classes="mb-2",
                disabled=("!filter_rays_enabled",),
            )

        # ── COMSOL 散射参数 ─────────────────────────────────────
        with vuetify.VCard(
            v_if="sim_source === 'comsol_scatter'",
            classes="pa-4 mb-2",
        ):
            vuetify.VCardTitle("COMSOL 平面波散射", classes="text-h6")
            html.Div(
                "2D 轴对称频域模型，平面波沿 +z 入射；仅支持轴向入射。"
                "计算可能需要数十秒到数分钟。",
                classes="text-caption mb-3 grey--text",
            )

            vuetify.VTextField(
                label="频率 (Hz)",
                v_model=("frequency", 3000),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VSelect(
                label="散射体几何",
                v_model=("sc_geometry_type", "sphere"),
                items=("sc_geometry_items", []),
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="半径 (m)",
                v_model=("sc_radius", 0.5),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="长度 (m，圆柱/胶囊)",
                v_model=("sc_length", 1.0),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
                hint="球体忽略此项",
            )
            vuetify.VTextField(
                label="中心 z (m)",
                v_model=("sc_z_center", 0.0),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="介质声速 (m/s)",
                v_model=("sc_sound_speed", 1500.0),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="介质密度 (kg/m³)",
                v_model=("sc_density", 1000.0),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="域半径 (m，0=自动)",
                v_model=("sc_domain_radius", 0.0),
                type="number",
                step="0.1",
                dense=True,
                classes="mb-2",
                hint="自动 = max(3R, 5λ)；远场指向性建议 ≥10λ",
            )
            vuetify.VTextField(
                label="PML 厚度 (m，0=自动)",
                v_model=("sc_pml_thickness", 0.0),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="最大网格尺寸 (m，0=自动)",
                v_model=("sc_mesh_hmax", 0.0),
                type="number",
                step="0.01",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="指向性采样数",
                v_model=("sc_n_angles", 181),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="场网格 nr",
                v_model=("sc_n_field_r", 129),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="场网格 nz",
                v_model=("sc_n_field_z", 129),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="声线条数",
                v_model=("sc_n_rays", 9),
                type="number",
                dense=True,
                classes="mb-2",
            )
            vuetify.VTextField(
                label="边界阻抗 (Pa·s/m，0=声硬)",
                v_model=("sc_impedance", 0.0),
                type="number",
                step="1000",
                dense=True,
                classes="mb-2",
                hint="0 = 刚性边界；非 0 为实验性阻抗边界",
            )

    return root
