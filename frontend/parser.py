"""
Bellhop 输入文件解析器（前端侧）

解析 Acoustic Toolbox Bellhop 输入文件，将参数映射到前端 state 变量，
供界面回填与仿真提交使用。包含两类文件：

1. 环境文件 (.env) —— parse_env() / apply_env_to_state()
2. 剖面文件 (.bty 海底地形 / .ati 海面剖面) —— parse_profile_file() /
   load_profile_upload()，解析为扁平 "r0,d0,r1,d1,..." 数值列表

.env 文件结构（Fortran list-directed 读取，'!' 为注释，'/' 为记录终止符）：
  'Title'                   ① 标题（跳过）
  freq                      ② 频率
  NMedia                    ③ 介质数（必须=1）
  'CVW'                     ④ 顶部选项：SSP类型(1) 顶边界BC(2) 衰减单位(3-4)
                             （顶 BC='A' 时下一行 6 值半空间）
  NPts Sigma Depth          ⑤ SSP 点数 / 粗糙度 / 底部深度
  z c × NPts                ⑥ SSP 点列
  'C'                       ⑦ 底部选项：底部BC(1)（A=半空间6值 / G=粒径2值）
                             （第2字符 '~'/'*' = 引用 .bty 地形文件）
  Nsd / sd × Nsd            ⑧⑨ 源深（可跨行）
  Nrd / rd × Nrd            ⑩⑪ 接收深
  Nrr / rr × Nrr            ⑫⑬ 接收距（单位 km）
  'C'                       ⑭ RunType：C相干 / I非相干 / E本征射线 / A到达
  Nalpha                    ⑮ 波束数（0=自动）
  min max /                 ⑯ 角度：arlpy 写 "min max /"；也支持显式角度列表
  deltas Boxz Boxr          ⑰ 步长与盒边界（Boxr 单位 km）——不映射

.bty / .ati 文件结构：
  'Title'          ① 标题行（带引号，跳过）
  N                ② 点数声明（单独一个数，跳过）
  range depth × N  ③ 点列（每行一对，空格或逗号分隔，容忍尾随 '/'）
  也兼容无标题/无点数声明的纯点列文件。
"""

import re

# Fortran 数字：支持 D/d 双精度指数（如 1.5D3）；可带尾随 '/' 终止符
_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[DdEe][+-]?\d+)?/?")
_STR_RE = re.compile(r"'([^']*)'")
_WORD_RE = re.compile(r"[^\s'/=]+")

# SSP 类型字母 → 平台插值方式
_SSP_INTERP = {"C": "linear", "S": "spline"}


def tokenize(text):
    """将 .env 文本（不含标题行）分词。

    Returns
    -------
    list[tuple]
        ("num", float) / ("str", str) / ("slash", None) / ("word", str)
    """
    tokens = []
    for line in text.splitlines():
        line = line.split("!", 1)[0].strip()   # 去注释
        if not line:
            continue
        i = 0
        while i < len(line):
            m = _STR_RE.match(line, i)
            if m:
                tokens.append(("str", m.group(1)))
                i = m.end()
                continue
            m = _NUM_RE.match(line, i)
            if m:
                tok = m.group(0)
                if tok.endswith("/"):
                    tokens.append(("num", float(tok[:-1].replace("D", "E")
                                                .replace("d", "e"))))
                    tokens.append(("slash", None))
                else:
                    tokens.append(("num", float(tok.replace("D", "E")
                                                .replace("d", "e"))))
                i = m.end()
                continue
            if line[i] == "/":
                tokens.append(("slash", None))
                i += 1
                continue
            m = _WORD_RE.match(line, i)
            if m:
                tokens.append(("word", m.group(0)))
                i = m.end()
                continue
            i += 1
    return tokens


def parse_env(text):
    """解析 .env 文本 → dict。任何节失败都记入 warnings，不抛异常。

    Returns
    -------
    dict
        键：title, frequency, ssp(扁平 [d0,c0,...]), ssp_interp,
        top_opt/top_bc/atten_units, bottom_depth, bottom_opt/bottom_bc,
        bty_file, bottom_soundspeed/density/absorption(kg/m³, dB/λ),
        source_depths[], receiver_depths[], receiver_ranges[](m),
        run_type, nbeams, min_angle, max_angle, warnings[]
    """
    lines = [l.split("!", 1)[0].rstrip() for l in text.splitlines()]
    body, title = [], ""
    for l in lines:
        if not l.strip():
            continue
        if not title:
            title = l.strip().strip("'\"")
            continue
        body.append(l)

    toks = tokenize("\n".join(body))
    n = len(toks)
    i = 0
    warnings = []
    out = {
        "title": title,
        "frequency": None,
        "ssp": [],
        "ssp_interp": "linear",
        "top_opt": "",
        "top_bc": "",
        "atten_units": "",
        "bottom_depth": None,
        "bottom_opt": "",
        "bottom_bc": "",
        "bottom_sigma": "",
        "bty_file": False,
        "bottom_soundspeed": None,
        "bottom_density": None,
        "bottom_absorption": None,
        "source_depths": [],
        "receiver_depths": [],
        "receiver_ranges": [],
        "run_type": "",
        "nbeams": 0,
        "min_angle": None,
        "max_angle": None,
        "warnings": warnings,
    }

    def take_num(what):
        nonlocal i
        while i < n and toks[i][0] == "slash":
            i += 1
        if i >= n:
            raise ValueError(f"缺少{what}")
        t, v = toks[i]
        if t != "num":
            raise ValueError(f"{what}位置不是数字: {v!r}")
        i += 1
        return v

    def take_str(what):
        nonlocal i
        while i < n and toks[i][0] == "slash":
            i += 1
        if i >= n:
            raise ValueError(f"缺少{what}")
        t, v = toks[i]
        if t in ("str", "word"):
            i += 1
            return v
        raise ValueError(f"{what}位置不是字符串: {v!r}")

    # ② 频率
    try:
        out["frequency"] = take_num("频率")
    except ValueError as e:
        warnings.append(f"频率解析失败: {e}")
        return out

    # ③ 介质数
    try:
        nmedia = int(take_num("介质数 NMedia"))
        if nmedia != 1:
            warnings.append(f"NMedia={nmedia}≠1（Bellhop 只支持单介质），已忽略")
    except ValueError as e:
        warnings.append(f"NMedia 解析失败: {e}")

    # ④ 顶部选项
    try:
        top_opt = take_str("顶部选项")
        out["top_opt"] = top_opt
        out["ssp_interp"] = _SSP_INTERP.get(top_opt[:1], "linear")
        if top_opt[:1] not in ("C", "S"):
            warnings.append(f"SSP 类型 '{top_opt[:1]}' 不支持，按线性插值处理")
        out["top_bc"] = top_opt[1:2] if len(top_opt) > 1 else ""
        out["atten_units"] = top_opt[2:4] if len(top_opt) > 2 else ""
        if out["top_bc"] == "A":
            for _ in range(6):
                take_num("顶半空间参数")
        elif out["top_bc"] not in ("V", "S", ""):
            warnings.append(f"顶部边界类型 '{out['top_bc']}' 与平台默认（真空/压力释放）不同，请留意")
        if out["atten_units"][1:2] == "F":
            for _ in range(4):
                take_num("体积衰减参数 (T,S,pH,z)")
        elif out["atten_units"][1:2] == "B":
            nb = int(take_num("生物衰减层数"))
            for _ in range(nb * 5):
                take_num("生物层参数")
        if len(top_opt) > 4 and top_opt[4] in ("~", "*"):
            warnings.append("顶部选项引用了地形文件 (.ati)，未导入")
    except ValueError as e:
        warnings.append(f"顶部选项解析失败: {e}")

    # ⑤⑥ SSP 头与点列
    try:
        npts = int(take_num("SSP 点数"))
        take_num("粗糙度 Sigma")
        out["bottom_depth"] = take_num("底部深度")
        for _ in range(npts):
            z = take_num("SSP 深度")
            c = take_num("SSP 声速")
            out["ssp"].extend([z, c])
    except ValueError as e:
        warnings.append(f"SSP 解析失败: {e}")
        return out

    # ⑦ 底部选项
    try:
        bot_opt = take_str("底部选项")
        out["bottom_opt"] = bot_opt
        out["bottom_bc"] = bot_opt[:1]
        if len(bot_opt) > 1 and bot_opt[1] in ("~", "*"):
            out["bty_file"] = True
            warnings.append("地形剖面在 .bty 文件中，请在界面「海底地形」手动输入")
        if out["bottom_bc"] == "A":
            out["bottom_sigma"] = take_num("粗糙度 Sigma")
            take_num("底半空间 zTemp")
            out["bottom_soundspeed"] = take_num("海底声速 alphaR")
            take_num("剪切波速 betaR（不映射）")
            rho = take_num("海底密度 rhoR (g/cm³)")
            out["bottom_density"] = rho * 1000.0          # g/cm³ → kg/m³
            alpha_i = take_num("海底吸收 alphaI")
            if out["atten_units"][:1] == "W":
                out["bottom_absorption"] = alpha_i        # dB/λ 直接可用
            else:
                warnings.append(f"衰减单位 '{out['atten_units']}' 非 dB/λ，"
                                f"海底吸收 alphaI={alpha_i} 未回填")
            take_num("剪切衰减 betaI")
        elif out["bottom_bc"] == "G":
            take_num("zTemp")
            take_num("粒径 Mz")
        elif out["bottom_bc"] not in ("V", "R", "S", "F", "P", ""):
            warnings.append(f"未知底部边界类型 '{out['bottom_bc']}'")
    except ValueError as e:
        warnings.append(f"底部选项解析失败: {e}")

    # ⑧⑨ 源深
    try:
        nsd = int(take_num("源深个数 Nsd"))
        for _ in range(nsd):
            out["source_depths"].append(take_num("源深"))
        if nsd > 1:
            warnings.append(f"Nsd={nsd}：仅回填第一个源深 "
                            f"{out['source_depths'][0]} m")
    except ValueError as e:
        warnings.append(f"源深解析失败: {e}")

    # ⑩⑪ 接收深
    try:
        nrd = int(take_num("接收深个数 Nrd"))
        for _ in range(nrd):
            out["receiver_depths"].append(take_num("接收深"))
        if nrd > 1:
            warnings.append(f"Nrd={nrd}：仅回填第一个接收深 "
                            f"{out['receiver_depths'][0]} m")
    except ValueError as e:
        warnings.append(f"接收深解析失败: {e}")

    # ⑫⑬ 接收距（km → m）
    try:
        nrr = int(take_num("接收距个数 Nrr"))
        for _ in range(nrr):
            out["receiver_ranges"].append(take_num("接收距") * 1000.0)
        if nrr > 1:
            warnings.append(f"Nrr={nrr}：仅回填第一个接收距离 "
                            f"{out['receiver_ranges'][0] / 1000:.2f} km")
    except ValueError as e:
        warnings.append(f"接收距解析失败: {e}")

    # ⑭ RunType
    try:
        out["run_type"] = take_str("运行类型 RunType")[:1]
    except ValueError as e:
        warnings.append(f"运行类型解析失败: {e}")

    # ⑮⑯ 波束数与角度
    try:
        nalpha = int(take_num("波束数 Nalpha"))
        out["nbeams"] = nalpha if nalpha > 0 else 0
        vals = []
        while len(vals) < max(nalpha, 2):
            if i >= n:
                break
            t, v = toks[i]
            if t == "num":
                vals.append(v)
                i += 1
            elif t == "slash":
                i += 1
                break
            else:
                break
        if vals:
            out["min_angle"] = min(vals)
            out["max_angle"] = max(vals)
    except ValueError as e:
        warnings.append(f"波束数/角度解析失败: {e}")

    # ⑰ deltas Boxz Boxr — 不映射，仅消费
    try:
        take_num("步长 deltas")
        take_num("盒深度 Boxz")
        take_num("盒距离 Boxr")
        warnings.append("步长 deltas 与盒边界 (Boxz/Boxr) 不支持，未回填")
    except ValueError:
        pass

    return out


def apply_env_to_state(state, parsed):
    """将解析结果回填到 Trame state 变量，返回汇总消息字符串。

    state 需要具备现有界面的全部参数键（由 frontend/app.py 初始化）。
    """
    filled = []
    warnings = list(parsed.get("warnings", []))

    def set_if(key, value, label):
        if value is not None:
            setattr(state, key, value)
            filled.append(label)

    set_if("frequency", parsed["frequency"], "频率")
    if parsed["ssp"]:
        state.ssp = ",".join(f"{v:g}" for v in parsed["ssp"])
        filled.append("SSP")
    state.soundspeed_interp = parsed.get("ssp_interp", "linear")
    set_if("bottom_depth", parsed["bottom_depth"], "水深")
    set_if("bottom_soundspeed", parsed["bottom_soundspeed"], "海底声速")
    set_if("bottom_density", parsed["bottom_density"], "海底密度")
    set_if("bottom_absorption", parsed["bottom_absorption"], "海底吸收")
    set_if("bottom_roughness", parsed["bottom_sigma"],"海底粗糙度")
    if parsed["source_depths"]:
        state.source_depth = parsed["source_depths"][0]
        filled.append("声源深度")
    if parsed["receiver_depths"]:
        state.receiver_depth = parsed["receiver_depths"][0]
        filled.append("接收深度")
    if parsed["receiver_ranges"]:
        state.range = parsed["receiver_ranges"][0]
        filled.append("传播距离")
    if parsed["min_angle"] is not None:
        state.min_angle = parsed["min_angle"]
        state.max_angle = parsed["max_angle"]
        filled.append("发射角范围")
    if parsed["nbeams"] is not None:
        state.nbeams = parsed["nbeams"]
        filled.append("波束数")
    rt = parsed.get("run_type", "")
    if rt in ("C", "I"):
        state.tl_mode = "coherent" if rt == "C" else "incoherent"
        filled.append("TL 模式")
    elif rt == "S":
        warnings.append("RunType='S' 半相干：平台不支持，仍计算相干+非相干 TL")

    if filled:
        msg = f"✅ 已导入：{'、'.join(filled)}"
    else:
        msg = "⚠️ 未解析到可回填的参数"
    if warnings:
        msg += "\n" + "\n".join(f"· {w}" for w in warnings)
    return msg


def decode_upload_content(content):
    """解码前端上传文件内容（base64 字符串 / bytes），返回文本或 None"""
    if isinstance(content, str):
        try:
            import base64
            return base64.b64decode(content).decode("utf-8", errors="replace")
        except Exception:
            return content                      # 非 base64，直接当原文
    if isinstance(content, (bytes, bytearray)):
        return bytes(content).decode("utf-8", errors="replace")
    return None


def parse_profile_file(text):
    """解析地形/海面剖面文件文本 → 扁平 [r0,d0,r1,d1,...] 数值列表。

    每行一个 "range depth" 对（空格或逗号分隔，容忍尾随 '/' 终止符）；
    跳过 '!#' 注释行与带引号的标题行；.bty/.ati 第二行的点数声明
    （单独一个数）自动跳过。
    """
    lines = []
    for l in text.splitlines():
        s = l.strip().replace(",", " ").replace("/", " ").strip()
        if not s or s.startswith(("!", "#", "'", '"')):
            continue
        try:
            nums = [float(x) for x in s.split() if x]
        except ValueError:
            continue                            # 跳过无法解析的行
        if nums:
            lines.append(nums)
    if lines and len(lines[0]) == 1:
        lines.pop(0)                            # .bty/.ati 点数声明行
    return [v for line in lines for v in line]


def load_profile_upload(files):
    """处理地形/海面文件上传，返回 (扁平数值列表, 提示消息)；无文件时返回 ([], "")"""
    if isinstance(files, dict):
        files = [files]
    if not files:
        return [], ""
    info = files[0]
    name = info.get("name", "unknown")
    text = decode_upload_content(info.get("content", ""))
    if not text or not text.strip():
        return [], f"⚠️ 文件 {name} 为空或无法读取"
    vals = parse_profile_file(text)
    if not vals:
        return [], f"⚠️ 文件 {name} 未解析到数值点"
    msg = ""
    if len(vals) % 2:
        vals = vals[:-1]                        # 丢弃不成对的最后一个值
        msg = f"⚠️ 点列数为奇数，已丢弃最后一个值；"
    return vals, f"{msg}✅ 已导入 {len(vals) // 2} 个点 (range,depth)"
