"""
信号参数 + 信道参数编辑面板

本模块定义左侧控制面板的 UI 布局，覆盖 Bellhop 全部参数，按组划分：
- 信号参数：频率、带宽、脉宽、源级、波形
- 信道参数：声源深度、接收深度、传播距离、方位角
- 声速剖面：SSP、SSP 插值方式
- 海底与地形：固定水深、海底地形剖面、地形插值、海底声速/密度/吸收/粗糙度
- 海面边界：海面剖面、海面插值
- 射线参数：最小/最大发射角、波束数
- 声源指向性：指向性图 (angle,dB)
- 3D 显示选项 / 声线参数筛选 / 运行按钮
所有输入控件通过 v-model 双向绑定到 Trame 的 state 对象。
"""

from trame.widgets import vuetify, html

def build_signal_panel(state, ctrl):
    """
        构建左侧控制面板的 Vuetify 卡片。

        :param state: Trame 状态对象，存储所有参数和界面状态
        :param ctrl: Trame 控制器对象，用于绑定按钮点击事件
        :return: VCard 组件（包含所有控件）
        """

    # 初始化 VSelect 的选项列表（只在首次调用时执行）
    state.waveform_items = ["CW",  "LFM", "HFM"]
    state.soundspeed_interp_items = [
        "linear",
        "spline",
    ]
    state.depth_interp_items = [
        "linear",
        "curvilinear",
    ]
    state.surface_interp_items = [
        "linear",
        "curvilinear",
    ]


    # 创建一张卡片，高度填充父容器
    with vuetify.VCard(classes="pa-4", style="height:100%; overflow-y:auto;") as card:
        # ---- 导入 Bellhop .env 文件 ----
        vuetify.VCardTitle("导入 Bellhop .env", classes="text-h6")

        # 上传 .env 文件，解析后自动回填下方各参数（不自动运行）
        vuetify.VFileInput(
            label="上传 .env 文件",
            v_model=("env_file", []),
            accept=".env,.txt",
            dense=True,
            classes="mb-2",
            # change=ctrl.on_env_upload,
        )

        # 显示解析结果与警告（多行文本）
        html.Div(
            "{{ env_upload_msg }}",
            classes="text-caption mb-3",
            style="white-space: pre-line; color: #66bb6a;",
        )

        # ---- 信号参数区域 ----
        vuetify.VCardTitle("信号参数", classes="text-h6")

        # 频率输入框：v_model 绑定到 state.frequency，默认 3000，数字类型，紧凑样式
        vuetify.VTextField(
            label="频率 (Hz)",
            v_model=("frequency", 3000),    # 绑定到 state.frequency，默认值 3000
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="带宽 (Hz)",
            v_model=("bandwidth", 500),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="脉宽 (s)",
            v_model=("duration", 0.1),
            type="number",
            dense=True,
            classes="mb-2"
        )
        vuetify.VTextField(
            label="源级 (dB)",
            v_model=("source_level", 180),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # 波形类型下拉选择框（items 为扁平字符串列表，见 _sig_inited 注释）
        vuetify.VSelect(
            label="波形类型",
            v_model=("waveform", "CW"),              # 绑定到 state.waveform，默认 "CW"
            items=("waveform_items", []),            # 选项来源于 state.waveform_items
            dense=True,
            classes="mb-3"
        )

        # ---- 信道参数区域 ----
        vuetify.VCardTitle("信道参数", classes="text-h6 mt-2")

        vuetify.VTextField(
            label="声源深度 (m)",
            v_model=("source_depth", 50),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="接收深度 (m)",
            v_model=("receiver_depth", 80),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="传播距离 (m)",
            v_model=("range", 10000),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="方位角 (°)",
            v_model=("bearing", 0),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # ---- 声速剖面区域 ----
        vuetify.VCardTitle("声速剖面", classes="text-h6 mt-2")

        # SSP 输入：字符串形式 "depth1,speed1,depth2,speed2,..."
        vuetify.VTextField(
            label="SSP (depth,speed,...)",
            v_model=("ssp", "0,1540,50,1525,100,1520,200,1500"),
            dense=True,
            classes="mb-2"
        )

        vuetify.VSelect(
            label="SSP 插值方式",
            v_model=("soundspeed_interp", "linear"),
            items=("soundspeed_interp_items", []),
            dense=True,
            classes="mb-3"
        )

        # ---- 海底与地形区域 ----
        vuetify.VCardTitle("海底", classes="text-h6 mt-2")

        vuetify.VTextField(
            label="水深 (m)",
            v_model=("bottom_depth", 200),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # 海底地形剖面 (.bty)：上传后覆盖固定水深
        vuetify.VFileInput(
            label="海底地形文件",
            v_model=("bathymetry_file", []),
            accept=".bty,.ati,.txt,.csv",
            dense=True,
            classes="mb-2",
            hint="非空时覆盖平海底"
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
            disabled=("!bathymetry",)   # 上传文件并解析成功后才启用
        )

        vuetify.VTextField(
            label="海底声速 (m/s)",
            v_model=("bottom_soundspeed", 1600),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="海底密度 (kg/m³)",
            v_model=("bottom_density", 1600),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="海底吸收 (dB/λ)",
            v_model=("bottom_absorption", 0.1),
            type="number",
            step="0.01",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="海底粗糙度 (m rms)",
            v_model=("bottom_roughness", 0.0),
            type="number",
            step="0.1",
            dense=True,
            classes="mb-2"
        )

        # ---- 海面边界区域 ----
        vuetify.VCardTitle("海面", classes="text-h6 mt-2")

        # 海面剖面 (.ati)：上传后覆盖平海面；高度正值向上
        vuetify.VFileInput(
            label="海面剖面文件",
            v_model=("surface_file", []),
            accept=".bty,.ati,.txt,.csv",
            dense=True,
            classes="mb-2",
            hint="非空时覆盖平海面"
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
            disabled=("!surface",)   # 上传文件并解析成功后才启用
        )

        # ---- 射线参数区域 ----
        vuetify.VCardTitle("射线参数", classes="text-h6 mt-2")

        vuetify.VTextField(
            label="最小发射角 (°)",
            v_model=("min_angle", -20),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="最大发射角 (°)",
            v_model=("max_angle", 20),
            type="number",
            dense=True,
            classes="mb-2"
        )

        vuetify.VTextField(
            label="波束数 (0=自动)",
            v_model=("nbeams", 0),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # ---- 声源指向性区域 ----
        vuetify.VCardTitle("声源指向性", classes="text-h6 mt-2")

        # 声源指向性图 (angle,dB 对)；空 = 全向
        vuetify.VTextField(
            label="指向性 (angle,dB,...)",
            v_model=("tx_directionality", ""),
            dense=True,
            classes="mb-2",
            placeholder="-10,-6,0,0,10,-6（空=全向）",
            hint="发射角与相对声源级 (dB)"
        )

        # ---- 信号处理区域 ----
        vuetify.VCardTitle("信号处理", classes="text-h6 mt-2")

        # 可选 AWGN：空 = 无噪声；数字 = 相对最强路径的信噪比 (dB)
        vuetify.VTextField(
            label="AWGN SNR (dB，空=无噪声)",
            v_model=("dsp_snr", ""),
            type="number",
            dense=True,
            classes="mb-2",
            placeholder="如 10（相对最强路径）",
        )

        # 调用后端 /api/dsp/process，基于本征声线做匹配滤波/脉冲压缩
        vuetify.VBtn(
            "信号处理分析",
            click=ctrl.on_dsp,
            color="secondary",
            block=True,
            classes="mb-2"
        )

        # ---- 3D 显示选项 ----
        vuetify.VCardTitle("3D 显示选项", classes="text-h6 mt-2")

        with vuetify.VRadioGroup(
            label="声线 (Rays)",
            v_model=("ray_mode", "all"),
            dense=True,
            classes="mb-3",
            color="primary"
        ):
            vuetify.VRadio(label="关闭", value="off")
            vuetify.VRadio(label="全部声线", value="all")
            vuetify.VRadio(label="本征声线", value="eigen")

        with vuetify.VRadioGroup(
            label="传播损失 (TL)",
            v_model=("tl_mode", "incoherent"),
            dense=True,
            classes="mb-3",
            color="primary"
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
            color="primary"
        )

        vuetify.VTextField(
            label="海面反射 ≤ 次数",
            v_model=("filter_surface_bounces_max", 2),
            type="number",
            dense=True,
            classes="mb-2",
            disabled=("!filter_rays_enabled",)
        )

        vuetify.VTextField(
            label="海底反射 ≤ 次数",
            v_model=("filter_bottom_bounces_max", 2),
            type="number",
            dense=True,
            classes="mb-2",
            disabled=("!filter_rays_enabled",)
        )

        # 分隔线
        vuetify.VDivider(classes="mb-3")

        # ---- 操作按钮与状态显示 ----
        # 点击按钮时调用 ctrl.on_run（在 app.py 中已注册）
        vuetify.VBtn(
            "运行仿真",
            click=ctrl.on_run,
            color="primary",
            block=True,
            classes="mb-2"
        )

        # 显示仿真状态，使用 Mustache 模板语法绑定 sim_status
        html.Div(
            "{{ '状态：' + sim_status }}",                 # 前端实时显示 state.sim_status 的值
            classes="text-caption text-center grey--text"
        )
    return card
