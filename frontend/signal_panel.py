"""
信号参数 + 信道参数编辑面板

本模块定义左侧控制面板的 UI 布局，包括：
- 信号参数：频率、带宽、脉宽、源级、波形
- 信道参数：声源深度、接收深度、传播距离、水深、SSP、方位角
- 运行按钮和状态显示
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
    # 使用 state._sig_inited 标志避免重复设置，同时防止 items 被当作响应式状态绑定
    if not hasattr(state, "_sig_inited"):
        state.waveform_items = [("CW", "CW"), ("LFM", "LFM"), ("HFM", "HFM")]
        state._sig_inited = True

    # 创建一张卡片，高度填充父容器
    with vuetify.VCard(classes="pa-4", style="height:100%; overflow-y:auto;") as card:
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

        # 波形类型下拉选择框
        vuetify.VSelect(
            label="波形类型",
            v_model=("waveform", "CW"),              # 绑定到 state.waveform，默认 "CW"
            items=("waveform_items", [("CW", "CW")]),   # 选项列表来源于 state.waveform_items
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
            label="水深 (m)",
            v_model=("bottom_depth", 200),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # SSP 输入：字符串形式 "depth1,speed1,depth2,speed2,..."
        vuetify.VTextField(
            label="SSP (depth,speed,...)",
            v_model=("ssp", "0,1540,50,1525,100,1520,200,1500"),
            dense=True,
            classes="mb-3"
        )

        vuetify.VTextField(
            label="方位角 (°)",
            v_model=("bearing", 0),
            type="number",
            dense=True,
            classes="mb-2"
        )

        # ---- 海底参数与射线角度 ----
        vuetify.VCardTitle("海底参数", classes="text-h6 mt-2")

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
