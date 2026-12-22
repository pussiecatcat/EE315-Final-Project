"""
用官方模板生成 Final Project 报告 DOCX：python report/build_report.py
输入：report/template.docx（电子系官方模板副本）、report/figures/*.png、results/*.json
输出：report/EE315_Final_Project_Report.docx（再由 Word 导出 PDF）
"""
import copy
import json
import math
import os
import re
import sys

import docx
import latex2mathml.converter
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from netsim.mac import DEFAULT_MTU  # noqa: E402
from netsim.transport import SEG_HDR  # noqa: E402

DEFAULT_MSS = DEFAULT_MTU - SEG_HDR
FIG = lambda f: os.path.join(HERE, "figures", f)
OUT = os.path.join(HERE, "EE315_Final_Project_Report.docx")
# MathML -> OMML 样式表随 Microsoft Office 安装；可用环境变量 MML2OMML_XSL 指定。
# 找不到时公式退化为居中的线性文本（仍可读，但不是 Word 可编辑公式）
_XSL_CANDIDATES = [os.environ.get("MML2OMML_XSL", ""),
                   "/Applications/Microsoft Word.app/Contents/Resources/mathml2omml.xsl",
                   r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL",
                   r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL"]
XSL = next((c for c in _XSL_CANDIDATES if c and os.path.exists(c)), None)
_xslt = etree.XSLT(etree.parse(XSL)) if XSL else None
if XSL is None:
    print("提示：未找到 MML2OMML.XSL，公式将以文本形式写入")


def J(name):
    with open(os.path.join(ROOT, "results", name), encoding="utf-8") as f:
        return json.load(f)


SH, CO, TR, CC = J("shannon.json"), J("coding.json"), J("transport.json"), J("concurrency.json")
FN, AD, WN = J("functional.json"), J("adaptive.json"), J("wireless_net.json")
WS, MOD, TESTS = J("wireless.json"), J("modulation.json"), J("tests.json")
if TESTS["failed"]:
    raise RuntimeError("测试未通过，请先检查 results/tests.json")
N_TESTS = len(TESTS["passed"])
ACK_GROUPS = [
    ("滑动窗口", TR["window_trials"]),
    ("噪声与编码", TR["noise"]),
    ("无线文件传输", list(WN["transport"].values())),
    ("自适应及固定方案", AD["trials"]),
]
ACK_RUNS = [r for _, group in ACK_GROUPS for r in group if r.get("phase", "complete") == "complete"]
if not ACK_RUNS or any(r["acked"] != r["segments"] or r["ack_wait_s"] < 0 for r in ACK_RUNS):
    raise RuntimeError("传输实验缺少完整的 ACK 记录")
ACK_TOTAL = sum(r["acked"] for r in ACK_RUNS)


def loc(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return sum(1 for _ in f)


def e(x, d=1):
    """科学计数法，使用真正的减号"""
    return f"{x:.{d}e}".replace("e-0", "e−").replace("e-", "e−").replace("e+00", "")

doc = docx.Document(os.path.join(HERE, "template.docx"))
BODY_CN, HEAD_CN, LATIN, MONO = "SimSun", "SimHei", "Times New Roman", "Courier New"


# ============================================================ 基础工具
def set_font(run, size=10.5, bold=None, italic=None, cn=BODY_CN, latin=LATIN, color=None):
    run.font.name = latin
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for k in ("w:ascii", "w:hAnsi", "w:cs"):
        rf.set(qn(k), latin)
    rf.set(qn("w:eastAsia"), cn)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def pfmt(p, align=None, first=None, before=0, after=0, line=1.3, left=None, hanging=None, keep=False):
    f = p.paragraph_format
    if align is not None:
        p.alignment = align
    f.space_before, f.space_after = Pt(before), Pt(after)
    f.widow_control = True
    f.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    f.line_spacing = line
    if first is not None:
        f.first_line_indent = Cm(first)
    if left is not None:
        f.left_indent = Cm(left)
    if hanging is not None:
        f.first_line_indent = Cm(-hanging)
    if keep:
        f.keep_with_next = True


TOKEN = re.compile(r"(\*\*.+?\*\*|\*.+?\*|`.+?`|_\{.+?\}|\^\{.+?\}|\[\[\d+(?:[,–-]\d+)*\]\])")


def add_rich(p, text, size=10.5, cn=BODY_CN, bold=False):
    """**粗体** *斜体(变量)* `代码` _{下标} ^{上标} [[1]] 引用"""
    for tok in TOKEN.split(text):
        if not tok:
            continue
        if tok.startswith("**"):
            r = p.add_run(tok[2:-2]); set_font(r, size, True, cn=HEAD_CN if cn == BODY_CN else cn)
        elif tok.startswith("`"):
            r = p.add_run(tok[1:-1]); set_font(r, size - 1, bold, cn=cn, latin=MONO)
        elif tok.startswith("_{"):
            r = p.add_run(tok[2:-1]); set_font(r, size, bold, cn=cn); r.font.subscript = True
        elif tok.startswith("^{"):
            r = p.add_run(tok[2:-1]); set_font(r, size, bold, cn=cn); r.font.superscript = True
        elif tok.startswith("[["):
            r = p.add_run("[" + tok[2:-2] + "]"); set_font(r, size, bold, cn=cn)
        elif tok.startswith("*"):
            r = p.add_run(tok[1:-1]); set_font(r, size, bold, True, cn=cn)
        else:
            r = p.add_run(tok); set_font(r, size, bold, cn=cn)
    return p


# ============================================================ 页眉 / 标题 / 作者
hp = doc.sections[0].header.paragraphs
for p in hp:
    for r in p.runs:
        if "Microwave" in r.text:
            r.text = "EE315 数据通信与网络"
            rpr = r._element.get_or_add_rPr()
            rf = rpr.find(qn("w:rFonts"))
            if rf is None:
                rf = OxmlElement("w:rFonts"); rpr.insert(0, rf)
            rf.set(qn("w:eastAsia"), HEAD_CN)

paras = doc.paragraphs
title = paras[1]
for r in title.runs[1:]:
    r._element.getparent().remove(r._element)
title.runs[0].text = "Final Project：全栈网络通信系统"
set_font(title.runs[0], 20, True, cn=HEAD_CN)
# 删除填写提示与多余空行（保留标题前后各一个空段）
for p in list(doc.paragraphs):
    if "字体：" in p.text:
        p._element.getparent().remove(p._element)

# 模板中结果行的最小高度会在跨页末尾留下大块空白。
tbl = doc.tables[0]
cell = tbl.cell(1, 0)
footer = doc.sections[0].footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
page = OxmlElement("w:fldSimple")
page.set(qn("w:instr"), "PAGE")
footer._p.append(page)
cps = cell.paragraphs
obj_label = cps[0]
res_label_xml = copy.deepcopy(cps[4]._element)
for p in cps[1:]:
    p._element.getparent().remove(p._element)


# ============================================================ 单元格内的内容构造
def P(text="", first=0.74, align=WD_ALIGN_PARAGRAPH.JUSTIFY, size=10.5, before=0, after=0, **kw):
    p = cell.add_paragraph()
    pfmt(p, align, first, before, after, **kw)
    add_rich(p, text, size)
    return p


def H1(text):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 10, 4, 1.2, keep=True)
    r = p.add_run(text); set_font(r, 14, True, cn=HEAD_CN)
    return p


def H2(text):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 6, 3, 1.2, keep=True)
    r = p.add_run(text); set_font(r, 12, True, cn=HEAD_CN)
    return p


def H3(text):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 4, 2, 1.2, keep=True)
    r = p.add_run(text); set_font(r, 10.5, True, cn=HEAD_CN)
    return p


def ITEM(label, text):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, None, 0, 0, left=0.74, hanging=0.74)
    add_rich(p, label + " " + text)
    return p


def omml(latex):
    mml = latex2mathml.converter.convert(latex)
    math_node = _xslt(etree.fromstring(mml)).getroot()
    # 部分 Office 样式表仍使用旧名 scrLvl，标准 OMML 在 argPr 下使用 argSz。
    for arg in math_node.iter(qn("m:argPr")):
        for level in arg.findall(qn("m:scrLvl")):
            level.tag = qn("m:argSz")
    return math_node


EQN = [0]


def EQ(latex, label=True):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 3, 3, 1.15)
    ts = p.paragraph_format.tab_stops
    ts.add_tab_stop(Cm(7.0), WD_TAB_ALIGNMENT.CENTER)
    ts.add_tab_stop(Cm(14.0), WD_TAB_ALIGNMENT.RIGHT)
    r = p.add_run("\t"); set_font(r)
    if _xslt is not None:
        p._element.append(etree.fromstring(etree.tostring(omml(latex))))
    else:
        r = p.add_run(latex); set_font(r, 10, italic=True, latin=MONO)
    if label:
        EQN[0] += 1
        r = p.add_run(f"\t({EQN[0]})"); set_font(r)
    return EQN[0]


FIGN, TABN = [0], [0]


def FIGURE(fname, caption, width=13.6):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.CENTER, 0, 4, 0, 1.0, keep=True)
    p.add_run().add_picture(FIG(fname), width=Cm(width))
    FIGN[0] += 1
    c = cell.add_paragraph()
    pfmt(c, WD_ALIGN_PARAGRAPH.CENTER, 0, 2, 6, 1.15)
    add_rich(c, f"图 {FIGN[0]}　{caption}", 9)
    return FIGN[0]


def _borders(tbl_el, spec):
    tblPr = tbl_el.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        sz = spec.get(edge)
        if sz:
            e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:color"), "000000")
        else:
            e.set(qn("w:val"), "nil")
        b.append(e)
    tblPr.insert_element_before(b, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")


def _cell_border(c, edge, sz):
    tcPr = c._tc.get_or_add_tcPr()
    bs = tcPr.find(qn("w:tcBorders"))
    if bs is None:
        bs = OxmlElement("w:tcBorders"); tcPr.append(bs)
    e = OxmlElement(f"w:{edge}")
    e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:color"), "000000")
    bs.append(e)


def TABLE(caption, header, rows, widths, size=9, align=None):
    TABN[0] += 1
    c = cell.add_paragraph()
    pfmt(c, WD_ALIGN_PARAGRAPH.CENTER, 0, 6, 2, 1.15, keep=True)
    add_rich(c, f"表 {TABN[0]}　{caption}", 9)
    t = cell.add_table(rows=len(rows) + 1, cols=len(header))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _borders(t._tbl, {"top": 12, "bottom": 12})
    t.autofit = False
    for col, width in zip(t.columns, widths):
        col.width = Cm(width)
    for j, w in enumerate(widths):
        for r in t.rows:
            r.cells[j].width = Cm(w)
    for i, row in enumerate([header] + rows):
        for j, txt in enumerate(row):
            cc = t.cell(i, j)
            cp = cc.paragraphs[0]
            a = (align[j] if align else "c")
            pfmt(cp, {"c": WD_ALIGN_PARAGRAPH.CENTER, "l": WD_ALIGN_PARAGRAPH.LEFT}[a], 0, 1, 1, 1.1)
            add_rich(cp, str(txt), size, bold=(i == 0))
            if i == 0:
                _cell_border(cc, "bottom", 6)
        # 行不跨页
        trPr = t.rows[i]._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        if i == 0:
            trPr.append(OxmlElement("w:tblHeader"))
    # python-docx 已在嵌套表格后插入空段落，不再重复添加。
    sp = cell.paragraphs[-1]
    pfmt(sp, None, 0, 0, 0, Pt(5))
    return TABN[0]


def CODE(text, size=8.5):
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        p = cell.add_paragraph()
        pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 0, 0, 1.05, left=0.3, keep=(i + 1 < len(lines)))
        pPr = p._element.get_or_add_pPr()
        shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), "F2F2F2")
        pPr.insert_element_before(shd, "w:tabs", "w:spacing", "w:ind", "w:jc")
        r = p.add_run(ln if ln else " "); set_font(r, size, cn=BODY_CN, latin=MONO)
    sp = cell.add_paragraph(); pfmt(sp, None, 0, 0, 0, Pt(5))


def Qf(x):
    return 0.5 * math.erfc(x / math.sqrt(2))


# ============================================================ Objective
P("本项目用课程提供的 `Cable` 模拟带衰减和高斯白噪声的信道。我们从传输一段比特流开始，逐步把点对点链路连接成星型网络，"
  "最后让多台主机在这张网络上可靠地交换文件。")
ITEM("（1）", "**点对点通信。** 实现调制、同步、解调和数据恢复，验证长消息分片和差错检测，比较不同噪声下的有效速率与香农容量。")
ITEM("（2）", "**多主机通信。** 设计地址和帧头，由交换机学习地址并转发，验证多主机同时发送、跨交换机通信和生成树防环。")
ITEM("（3）", "**扩展功能。** 在星型网络中验证可靠传输、信道编码、应用协议、链路自适应和并发访问，并比较多支路接收与双天线波束成形。")
P(f"实验环境为 {TESTS['system']}、Python {TESTS['python']}、NumPy {TESTS['numpy']} 和 Matplotlib {TESTS['matplotlib']}。"
  "文中实测值均来自软件仿真。定量表格和曲线读取 `results` 下的实验记录，波形示例按给定参数绘制。"
  "文件大小按 1 KB = 1 000 B 计，KiB 使用 1 024 B。")

cell._tc.append(res_label_xml)

# ============================================================ 1 总体设计
H1("1　系统总体设计")
H2("1.1　分层结构")
P("主机从应用层依次向下封装消息，交换机只处理物理层和链路层（图 1）。交换机将入端口的波形解调、校验，再由出端口调制为新的波形。"
  "每条全双工有线链路含两个方向的 `Cable`。把 `Cable.transmit` 的输出置零后，远端收不到消息，恢复信号后可以再次交付。"
  "本机回环直接交给本机上层。表 1 列出各模块的职责。")
FIGURE("f01_arch.png", "系统分层结构（以 H1 经交换机与 H3 通信为例）", width=11.0)
mods = [("netsim/phy.py", "物理层", "5 种调制解调、FFT 帧同步、增益/SNR 估计、PHY 头、MRC 合并、MCS 表"),
        ("netsim/coding.py", "物理层", "CRC-32、CRC-8、Hamming(7,4) 编译码"),
        ("netsim/mac.py", "链路层", "MAC 帧格式、分片与重组、整条消息 CRC"),
        ("netsim/network.py", "链路层/交换", "线路、网卡、主机、交换机、生成树、链路自适应、拓扑"),
        ("netsim/transport.py", "传输层", "连接管理、选择重传、ACK/NAK、RTO、流量控制、RST"),
        ("netsim/app.py", "应用层", "MFTP/1.0 服务器与客户端"),
        ("netsim/wireless.py", "扩展", "衰落、接收分集、2×2 SVD 预编码与合并、符号级仿真")]
rows1 = [[f, l, d, str(loc(f))] for f, l, d in mods]
TABLE(f"代码模块划分（核心协议栈共 {sum(int(r[3]) for r in rows1)} 行）", ["文件", "层次", "主要内容", "行数"],
      rows1, [3.4, 2.0, 7.0, 1.2], align="llll")
H2("1.2　仿真参数")
P("除特别说明外，实验使用表 2 的默认参数。`Cable` 的幅度衰减因子为 e^{−αL/100}，"
  "默认 α = 0.1、L = 100 m 时 g = e^{−0.1} ≈ 0.905；`noise_level` 即每个采样点上高斯噪声的标准差 σ。")
TABLE("默认仿真参数",
      ["参数", "取值", "说明"],
      [["采样率 *f*_{s}", "1 MHz（传输层/并发/自适应实验取 4 MHz）", "仅用于把“每采样点”换算为“每秒”"],
       ["每符号采样数 *N*（sps）", "16", "香农实验中扫描 4/8/16/32"],
       ["载波", "每符号 *c* = max(1, ⌊N/8⌋) 个整周期", "保证符号间相位连续"],
       ["发射幅度 *A*", "1.0", "所有调制方式相同"],
       ["Cable", "L = 100 m，α = 0.1，σ 可调", "幅度增益 g ≈ 0.905"],
       ["MAC MTU", "128 字节", "超过即分片"],
       ["传输层", "窗口 8、接收缓冲 32 段、初始 RTO 0.3 s", f"MSS = {DEFAULT_MTU} − {SEG_HDR} = {DEFAULT_MSS} 字节"],
       ["随机种子", "默认 2024，功能实验 315", "各实验独立启动，详见第 5 节"]],
      [3.6, 5.0, 5.0], align="lll")

# ============================================================ 2 Level 1
L1d = FN["level1"]
H1("2　Level 1：点对点通信")
H2("2.1　比特流生成与恢复")
P("发送端把字符串按 UTF-8 编码为字节，再按“高位在前”展开成 0/1 比特流（`np.unpackbits`）；也可直接用随机数生成器产生 "
  "0/1 序列模拟上层比特流。比特流长度不必是 8 的倍数：发送端在末字节补 0，并把补位数（0～7）写进 PHY 头，"
  "接收端据此恢复出与发送完全相同长度的比特流。")
H2("2.2　调制与解调")
P("所有调制都是实数通带信号。第 *k* 个符号占 *N* 个采样点，载波在每个符号内有 *c* 个整周期。"
  "以 BPSK 为例，比特 *b*_{k} 映射为 *d*_{k} = 2*b*_{k} − 1，发送采样为")
EQ(r"s[kN+n] = A\, d_k \cos\left(\frac{2\pi c n}{N}\right),\quad n = 0,1,\dots,N-1")
P("ASK（OOK）用 *d*_{k} ∈ {0, 1}；BFSK 用两个正交音（每符号 *c* 与 2*c* 个周期）；QPSK 与 16QAM 在同相和正交两路上各承载 1 或 2 比特，"
  "16QAM 每路电平为 {−3, −1, 1, 3} 并采用 Gray 映射，各方式平均符号能量归一化（OOK 除外）。"
  "接收端用匹配滤波（相关）解调：先除以由前导码估计的信道增益 *ĝ*，再与载波相关，")
EQ(r"y_k = \frac{2}{N A}\sum_{n=0}^{N-1} \frac{r[kN+n]}{\hat{g}}\cos\left(\frac{2\pi c n}{N}\right)")
P("BPSK 判决门限为 0，OOK 为 0.5，FSK 比较两路相关值的大小，QPSK/16QAM 在 I、Q 两路分别判决。"
  "图 2 给出同一段比特在五种调制下的发送与接收波形。")
FIGURE("f03_waveforms.png", "字符串“Hi”的前 8 比特在五种调制下的波形（蓝：发送；红：经 Cable 后，σ = 0.2）")
H2("2.3　突发结构与帧同步")
P("每次调用 `Cable.transmit()` 传输一个“突发”。为模拟异步到达，突发前后各插入 0～64 个随机长度的空闲采样，"
  "接收端事先不知道帧从哪里开始。突发结构为：")
CODE("[空闲] [前导 26 bit] [PHY 头 32 bit 经编码变为 56 bit] [载荷] [空闲]")
P("两个 Barker-13 序列[[1]]拼接成前导码，用 BPSK 调制。接收端用 FFT 计算互相关，记其幅度为 *R*(*k*)。"
  "先找到首个达到最大幅度 70% 的位置 *k*_{0}，再在其后一个前导码长度 *L* 内找局部最大值。"
  "这样可以降低载荷中重复前导码图案的干扰。测试中即使在帧前加入 5 000 个噪声采样，仍能恢复载荷。"
  "在该窗口内选取起点并估计信道增益，计算式为")
EQ(r"k^*=\mathop{\mathrm{arg\,max}}_{k_0\leq k<k_0+L} R(k),\qquad \hat{g}=\frac{\sum_n r[k^*+n]\,p[n]}{\sum_n p[n]^2}")
P("其中 *ĝ* 包含符号（相位反转时为负），用于 ASK/16QAM 的幅度归一化；SNR 估计为 *ĝ*²·mean(*p*²) 与残差 *r* − *ĝp* 的功率之比。"
  "若归一化相关系数低于 0.3 则判为无信号。PHY 头包含载荷长度（16 bit）、调制方式（4 bit）、编码标志（1 bit）、"
  "末字节补位数（3 bit）与 CRC-8（8 bit），统一用 BPSK + Hamming 发送，因此每一帧都可以独立选择载荷的调制和编码方式"
  "（类似 IEEE 802.11 的 SIGNAL 域），这是第 4.4 节链路自适应的基础。"
  f"图 3 是 σ = 0.3 时的一个实际突发。在第 2.5 节的点对点测试中，{L1d['bitstream']['n_bits']} bit 随机比特流"
  f"补齐到 64 位发送。在实测 SNR {L1d['bitstream']['snr_db']:.1f} dB 下，去掉补位后有 {L1d['bitstream']['errors']} 位出错，"
  f"增益估计 {L1d['bitstream']['gain']:.3f}（理论 0.905）。")
FIGURE("f02_burst.png", "一个 BPSK 突发的发送与接收波形及其结构")
H2("2.4　MAC 帧、差错检测与分片")
P("MAC 帧格式见表 3，头部 9 字节、尾部 CRC-32。CRC-32 采用 IEEE 802.3 多项式[[2]]（反射形式 0xEDB88320），覆盖头部和载荷，"
  "自行实现的查表算法与 `zlib.crc32` 的结果一致（由单元测试核对）。接收端 CRC 校验失败则直接丢弃该帧，"
  "通过校验的帧仍有漏检的可能，实验中另与发出的内容比较。")
TABLE("MAC 帧格式",
      ["字段", "长度", "含义"],
      [["DST / SRC", "1 B / 1 B", "目的 / 源地址，0x01～0xFE 为主机，0xFF 为广播，0x00 保留给交换机控制帧"],
       ["PROTO", "1 B", "上层协议号：0x00 生成树 BPDU，0x01 原始消息，0x06 传输层段"],
       ["MSGID", "2 B", "消息编号（每台主机循环递增，65 536 条后回绕）"],
       ["FRAGIDX / FRAGCNT", "1 B / 1 B", "分片序号与分片总数（最多 255 片）"],
       ["LENGTH", "2 B", "本帧载荷长度"],
       ["PAYLOAD", "≤ 128 B", "上层数据"],
       ["CRC-32", "4 B", "覆盖以上全部字段"]],
      [3.6, 2.4, 7.6], align="lll")
P("超过 MTU（128 字节）的消息先在前面附加 4 字节的整条消息 CRC-32，再切成多个帧，每帧带相同的 MSGID 和各自的分片序号；"
  "接收端按（SRC, PROTO, MSGID）收集分片，收齐后按序号拼接并校验整条消息的 CRC，乱序到达也能正确重组，5 s 内未收齐的残片被丢弃。"
  "整条消息的校验有助于检出消息编号回绕引起的误拼。"
  "分片数、序号与载荷均相同的重复片直接忽略。若分片总数改变，或同一序号对应不同内容，则清空旧片后重新收集。"
  "单条 RAW 消息的最大长度为 255 × 128 − 4 = 32 636 字节。")
H2("2.5　传输结果与噪声下的表现")
P(f"端到端功能测试（`experiments/exp_functional.py`，种子 {FN['seed']}）：{L1d['bitstream']['n_bits']} bit 随机比特流在 σ = 0.3 下"
  f"恢复出 {L1d['bitstream']['n_rx']} bit、错误 {L1d['bitstream']['errors']} 个；"
  f"字符串“{L1d['string']['text']}”（{L1d['string']['bytes']} 字节）在 σ = 0.2 下{'正确' if L1d['string']['ok'] else '未能'}收到；"
  f"{L1d['long']['bytes']} 字节的长消息（加 4 字节消息 CRC 后）被切为 {L1d['long']['frames']} 个分片，接收端重组后"
  f"{'与原文逐字节一致' if L1d['long']['ok'] else '不一致'}。分片边界测试中 0、1、127、128、129、256、1 000 字节和最大长度的消息均正确收到，"
  "超过最大长度时发送端明确报错。")
nb = L1d["noise_table"][0]["frame_bits"]
P(f"为考察噪声的影响，在每个噪声水平下发送 200 个载荷 128 字节的帧（MAC 帧共 141 字节 = {nb} bit，BPSK，*N* = 16），"
  "结果见表 4。对 BPSK，每比特接收能量 *E*_{b} = *g*²*A*²*N*/2，噪声单边功率谱密度 *N*_{0} = 2σ²，理论误码率与帧成功率为")
EQ(r"P_b = Q\left(\sqrt{\frac{2E_b}{N_0}}\right) = Q\left(\sqrt{\frac{g^2 A^2 N}{2\sigma^2}}\right),\qquad P_{\mathrm{frame}} = (1-P_b)^{" + str(nb) + "}")
rows4 = []
for r in L1d["noise_table"]:
    rows4.append([f"{r['noise']}", "∞" if r["snr_db"] is None else f"{r['snr_db']:.1f}".replace("-", "−"),
                  "0" if r["ber"] == 0 else e(r["ber"]), "—" if r["noise"] == 0 else e(r["ber_theory"]),
                  str(r["crc_detected"]), f"{r['success'] * 100:.1f}%", f"{r['success_theory'] * 100:.1f}%"])
TABLE("BPSK 在不同噪声下的传输表现（每点 200 帧）",
      ["σ", "实测 SNR (dB)", "实测 BER", "理论 BER", "CRC 检出帧", "实测成功率", "理论成功率"],
      rows4, [1.2, 2.2, 2.0, 2.0, 2.0, 2.0, 2.0])
r8 = next(r for r in L1d["noise_table"] if r["noise"] == 0.8)
P(f"σ = 0.8 时，实测 BER 为 {e(r8['ber'])}，理论值为 {e(r8['ber_theory'])}。实测帧成功率为 {r8['success']:.1%}，"
  f"在各比特独立出错、同步和 PHY 头正确的假设下，理论值为 {r8['success_theory']:.1%}。"
  f"每个 MAC 帧包含 {nb} 位，少量比特错误就能使整帧失效。"
  f"表 4 共发送 {sum(r['frames'] for r in L1d['noise_table']):,} 帧，"
  f"PHY 未恢复 {sum(r['phy_lost'] for r in L1d['noise_table'])} 帧，"
  f"帧校验拒收 {sum(r['crc_detected'] for r in L1d['noise_table'])} 帧，"
  f"通过校验但内容有误的有 {sum(r['undetected'] for r in L1d['noise_table'])} 帧。"
  "另对一个满载帧逐位翻转，每次仅改一位，所有单比特错误均被检出。")
H2("2.6　传输速率与香农容量的比较")
P("假设每个实数采样点对应一个自由度，取等效带宽 *B* = *f*_{s}/2。按香农公式[[3]]计算容量")
EQ(r"C = B\log_2(1+\mathrm{SNR}) = \frac{f_s}{2}\log_2(1+\mathrm{SNR})")
P("其中 SNR 用 `Cable.get_signal_stats()` 测得的每采样信噪比（由 dB 换算为线性值）。对每个噪声水平，实验尝试 3 种调制（BPSK/QPSK/16QAM）"
  "× 4 种 *N*（32/16/8/4）× 有无 Hamming 编码共 24 种配置，每种发送 25 个载荷为 128 字节的 MAC 帧，计入前导码、PHY 头、空闲和 CRC，"
  "以成功交付的载荷比特数除以占用的信道时间作为有效速率，取 24 种配置中的最大值。结果见图 4 和表 5。")
FIGURE("f05_shannon.png", "不同噪声下的实测有效速率与香农容量（*f*_{s} = 1 MHz）")
rows5 = []
for r in SH:
    rows5.append([f"{r['noise']}", f"{r['snr_db']:.1f}".replace("-", "−"), f"{r['capacity'] / 1e3:.0f}",
                  f"{r['best'] / 1e3:.1f}", r["best_cfg"].replace("none", "—").replace("/raw", "").replace("/H74", " + Hamming").replace("/", " "),
                  f"{r['best'] / r['capacity'] * 100:.0f}%"])
TABLE("各噪声水平下的最优配置与效率",
      ["σ", "SNR (dB)", "容量 (kb/s)", "最优速率 (kb/s)", "最优配置", "效率"], rows5, [1.2, 1.8, 2.2, 2.6, 4.2, 1.6])
best = max(r["best"] for r in SH)
effs = [r["best"] / r["capacity"] for r in SH if r["best"] > 0]
P(f"在 {len(SH)} 个噪声点中，实测有效速率都小于该模型下的容量。最高速率为 {best / 1e3:.1f} kb/s。"
  f"非零最优速率占容量的 {min(effs):.2%}～{max(effs):.2%}。另有 {len(SH)-len(effs)} 个噪声点在有限样本内未成功交付。"
  "有效速率与容量的差距主要来自以下三项。")
ITEM("（1）", "**符号率。** 本次扫描的最小 *N* 为 4，对应符号率 *f*_{s}/4。即使 16QAM 每符号携带 4 bit，"
     "原始速率上限也只有 1 bit/采样 = 1 Mb/s，而 27 dB 时容量约 4.4 Mb/s。")
ITEM("（2）", f"**帧开销。** 16QAM、*N* = 4 时，前导码占 104 个采样，PHY 头占 224 个，MAC 帧占 {nb} 个，空闲平均约 16 个。"
     f"有效载荷为 1 024 bit，速率约为 1 024 bit / ({104 + 224 + nb + 16} μs) ≈ {1024 / (104 + 224 + nb + 16):.3f} Mb/s，与实测最高 {best / 1e3:.0f} kb/s 一致。")
ITEM("（3）", "**纠错冗余。** Hamming(7,4) 要用 7 个编码位携带 4 个信息位。噪声较小时，冗余直接降低有效速率。"
     "噪声增大后，成功交付帧数的增加可能抵消这部分开销。")
P("表 5 的最大值来自离线遍历。实际网络在发送前只能利用已收到的帧估计信噪比，第 4.4 节给出在线选择的结果。")

# ============================================================ 3 Level 2
L2 = {r["scene"]: r for r in FN["level2"]}
H1("3　Level 2：多主机通信")
H2("3.1　网络拓扑")
P("采用星型拓扑（图 5a）：每台主机只用一条全双工链路（两根 `Cable`）连接到中心交换机，"
  "*n* 台主机只需 *n* 条链路，而全连接需要 *n*(*n* − 1)/2 条。为验证多跳转发，还搭建了两台交换机级联的树形拓扑（图 5b），"
  "以及三台交换机成环的拓扑（图 5c），用于验证生成树协议。")
FIGURE("f06_topology.png", "Level 2 使用的三种拓扑")
H2("3.2　寻址机制与帧头设计")
P("每台主机分配 1 字节地址（0x01～0xFE），0xFF 为广播地址，0x00 保留给交换机之间的控制帧，地址写在 MAC 帧头的 DST/SRC 字段（表 3）。"
  "主机网卡只接收 DST 等于自身地址或广播地址的帧，其余直接丢弃；收到的帧再按 PROTO 字段分发给原始消息队列或传输层。"
  "发送时先校验目的地址，非法地址立即报错；目的地址等于本机时走本机回环（同 127.0.0.1），不经过网卡和信道。"
  "创建网络时拒绝重复的设备名和主机地址。分片编号与数量字段支持最多 255 片，交换机和目的主机都校验帧 CRC。")
H2("3.3　交换机的转发逻辑")
P("交换机为每个端口运行一个接收线程。收到突发后，按以下步骤处理。", keep=True)
ITEM("①", "解调并做 CRC-32 校验，坏帧直接丢弃；生成树 BPDU 交给控制平面处理；入端口处于阻塞状态时丢弃数据帧；")
ITEM("②", "**学习**：在转发表中记录“源地址 SRC 位于入端口”，表项 300 s 未刷新则老化删除；")
ITEM("③", "**查表**：DST 为广播或表中没有 DST 时，泛洪到除入端口外所有处于转发状态的端口；DST 位于入端口时过滤（丢弃）；否则单播到对应端口；")
ITEM("④", "把帧放入目的端口的输出队列（容量 256），由该端口的发送线程重新调制后发出（固定模式沿用入帧的调制编码，自适应模式按出端口链路重新选择）。")
P("交换机采用存储转发：每一跳都把模拟信号恢复成比特再重新生成波形，噪声不会沿路径累积，"
  "每条链路都有可能因误码丢帧。若两条链路成功概率相同且相互独立，单帧两跳成功概率为单跳成功概率的平方。")
H3("生成树协议（简化 IEEE 802.1D）")
P("三台交换机连成环时，同一广播帧可能绕环反复转发。"
  "网络中有多台交换机时，各交换机每 0.1 s 在每个端口发送 BPDU =（根桥 ID，到根代价，本桥 ID，端口号），BPDU 与数据帧一样调制后经过 `Cable`。"
  "收到 BPDU 后，以向量（根桥, 代价 + 1, 发送桥, 发送端口）最优的端口为根端口；"
  "若本桥向某网段通告的向量优于从该端口收到的向量（或从未收到 BPDU，例如接主机的端口），该端口为指定端口；其余端口阻塞。"
  "启动后 0.6 s 内各端口只收发 BPDU，之后按角色进入转发或阻塞状态，`Network.start()` 等待 1 s 收敛后才让主机开始通信。")
H2("3.4　多主机同时发送")
burst = CC["burst"]
raw, reliable = burst["raw"], burst["transport"]
P("星型网络中各台主机有独立的全双工线路。交换机对入端口并行解调和查表，发往同一出口的帧在输出队列中排队。"
  "作为对照，单访问交换机忙于处理一帧时直接丢弃其他端口到达的帧。第 4.6 节比较两者。")
P("**三源突发汇聚。** H1、H2、H3 分别向 H4 连发 200 条消息，按源地址、序号和完整载荷核验。"
  "本项关闭按采样计算的发送时延，考察突发流量下的队列行为，不能据此计算实际线路的负载倍数。"
  f"RAW 交付 {raw['verified']}/{raw['expected']} 条，交换机队列丢弃 {raw['queue_drop']} 帧。"
  f"开启可靠传输后交付 {reliable['verified']}/{reliable['expected']} 条，队列丢弃 {reliable['queue_drop']} 帧，"
  f"重传 {reliable['retx']} 次。窗口限制了在途段数，因此两种模式下进入队列的流量也不同。")
H2("3.5　运行结果")
P("表 6 汇总了 `exp_functional.py` 的测试结果。下面摘录 `demos/demo_level2.py` 中首次单播及回复的转发过程。")
CODE("H1 -> H3（交换机尚不知道 H3）\n"
     "[SW] 学习: 地址 0x01 位于端口 0\n"
     "[SW] 端口 0 收到 [RAW 0x01->0x03 msg#0 frag 1/1 17B] -> 未知目的，泛洪 到端口 [1, 2, 3]\n"
     "[H3] 收到来自 0x01 的完整消息 17B        （H2、H4 因 DST 不匹配丢弃）\n"
     "H3 -> H1（交换机已学到 H1）\n"
     "[SW] 学习: 地址 0x03 位于端口 2\n"
     "[SW] 端口 2 收到 [RAW 0x03->0x01 msg#0 frag 1/1 26B] -> 查表转发 到端口 [0]")


def recv_str(d):
    return "，".join(f"{k} 收 {v}" for k, v in d.items() if v) or "无"


s1 = L2["H1 -> H3（首次）"]
rows6 = [["H1 → H3（首次）", s1["action"], recv_str(s1["received"]) + f"；H2、H4 各丢弃 {s1['not_mine']['H2']} 帧"],
         ["H3 → H1", L2["H3 -> H1"]["action"], recv_str(L2["H3 -> H1"]["received"])],
         ["H2 广播（0xFF）", L2["H2 广播"]["action"], recv_str(L2["H2 广播"]["received"])],
         ["H1→H2、H2→H3、H3→H4、H4→H1 同时各 5 条（每条 2 个分片）", L2["4 台主机同时互发各 5 条（每条 2 个分片）"]["action"],
          recv_str(L2["4 台主机同时互发各 5 条（每条 2 个分片）"]["received"])],
         ["H1 发给自己", L2["H1 发给自己"]["action"], recv_str(L2["H1 发给自己"]["received"])],
         ["两级交换：12 种源/目的组合", "SW2 的级联口为根端口，无阻塞端口", f"共收到 {L2['两级交换全部 12 种组合']['received_total']}/12"]]
ring = L2["三台交换机成环 + 广播"]
blocked = [f"{n} p{i}" for n, roles in ring["roles"].items() for i, r in enumerate(roles) if r == "blocked"]
rows6.append(["三台交换机成环 + H1 广播", f"根桥 S1；阻塞 {', '.join(blocked)}",
              f"H2 收到 {ring['h2_received']} 次；1 s 与 2 s 时总转发帧数 {sum(ring['fwd_1s'])}、{sum(ring['fwd_2s'])}（不再增长）"])
TABLE("Level 2 转发场景（星型网络 σ = 0.2，级联与环网使用默认噪声）", ["场景", "交换机行为", "结果"], rows6, [4.4, 5.0, 4.2], align="lll")
P("首次发送时，H3 的地址尚未进入转发表，交换机向其他端口泛洪。H3 回复时已可查到 H1 的端口，因此只转发到 p0。"
  "跨两台交换机的路径 H1 → SW1 → SW2 → H4 包含三段链路。在环网中，生成树阻塞冗余端口，H2 只收到一次广播。")

# ============================================================ 4 Level 3
H1("4　Level 3：扩展功能")
H2("4.1　传输层：可靠传输协议")
H3("（1）设计")
P(f"项目自定义的可靠传输协议 RTP 使用 MAC 的 PROTO = 0x06，段头 {SEG_HDR} 字节（表 7）。"
  "连接由本地端口、对端地址和对端端口标识。SYN 与 SYN-ACK 交换双方初始接收窗口，FIN 与 FIN-ACK 释放连接。"
  "未监听端口返回 RST，临时端口 100～254 耗尽时直接报错。"
  f"每段装入一个 MAC 帧，默认 MSS 为 {DEFAULT_MSS} 字节。最后一段携带 EOM 标志，接收端只向应用交付完整消息。")
TABLE("传输层段头格式",
      ["字段", "长度", "含义"],
      [["SPORT / DPORT", "1 B / 1 B", "源 / 目的端口"],
       ["FLAGS", "1 B", "SYN、ACK、FIN、NAK、EOM、DATA、PROBE、RST"],
       ["SEQ", "4 B", "数据段序号，或 ACK 单独确认的序号"],
       ["ACK", "4 B", "累计确认小于该值的所有段"],
       ["RWND", "2 B", "接收端剩余缓冲（段），用于流量控制"]],
      [3.2, 1.9, 8.5], align="lll")
P("可靠传输采用**选择重传**滑动窗口[[4]]。")
ITEM("（a）", "**确认。** 每段返回一个 ACK。SEQ 指明单独确认的段，ACK 字段累计确认此前各段，可弥补部分 ACK 丢失。乱序段先缓存，补齐后按序交付。")
ITEM("（b）", "**快速重传。** 若收到的序号大于期望值，接收端立即发 NAK 请求缺段。若该段距上次发送已超过一个 SRTT，发送端立即重传。")
ITEM("（c）", "**超时重传。** 发送线程取出数据段、交给 MAC 时启动计时器，本机排队不计入 RTT。按 Karn 规则[[7]]只从未重传的段取得样本 *R*，再用 Jacobson/Karels 算法[[5]][[6]]更新波动量与平滑往返时间。")
EQ(r"\mathrm{RTTVAR} \leftarrow \tfrac{3}{4}\mathrm{RTTVAR} + \tfrac{1}{4}\left|\mathrm{SRTT}-R\right|,\quad \mathrm{SRTT} \leftarrow \tfrac{7}{8}\mathrm{SRTT} + \tfrac{1}{8}R")
P("基础 RTO 取 SRTT + 4 × RTTVAR，限制在 0.05～1 s。各段独立退避，最多等待基础 RTO 的 4 倍，且不超过 1 s。")
ITEM("（d）", "**流量控制。** 接收端用总容量减去乱序缓存和已完成但未读的段数，最低通告为零。发送端按配置窗口与 rwnd 的较小值发送。"
     "对端窗口为零且有消息排队时，发送端周期性发出不占序号的 PROBE。应用读走消息后，接收端主动更新窗口。")
P("`send` 等待各段进入窗口，`flush` 等待确认。排队超时时，尚未发送的消息可以撤回，部分发出的消息须复位连接，避免与下一条拼接。"
  "`close` 先停止接收新写入，待所有数据获确认后才发送 FIN。数据确认和 FIN 握手共用一个时限。"
  "超时会报告当前阶段，调用方可重试关闭或用 `abort` 主动复位。")
H3("（2）结果")
w = TR["window"]
P("**窗口与吞吐。** 在星型网络上传输 8 000 B，发送时延按 4 MHz 采样率折算，另给每段物理链路增加 10 ms 传播时延。"
  "从建连后提交数据计时，到接收端取得完整消息为止。另等全部 ACK 返回，再统计重传。每个窗口测三轮取中位数。"
  f"从停等到窗口 16，吞吐从 {w[0]['goodput']/1e3:.1f} 增至 {w[4]['goodput']/1e3:.1f} kb/s，"
  f"为原来的 {w[4]['goodput']/w[0]['goodput']:.2f} 倍。窗口 32 时为 {w[5]['goodput']/1e3:.1f} kb/s。")
P(f"停等平均每段用时 {w[0]['time'] / w[0]['segments'] * 1000:.1f} ms。一次往返经过四次单向传播，额外延迟就有 40 ms。"
  "此外，满载 MAC 帧共 1 128 bit，还有 26 bit 前导与 56 bit 物理层头。按每比特 16 个采样点计算，"
  "一段链路上的满载帧发送时长约 4.84 ms，另加随机空闲、排队和软件处理开销。滑动窗口允许多个段同时在途。")
FIGURE("f08_transport.png", "传输层性能。（a）窗口与吞吐中位数（b）不同噪声下传输 12 KB 的每段平均重传次数")
nz = {(r["noise"], r["coding"]): r for r in TR["noise"]}
unc8, cod8 = nz[(.8, False)], nz[(.8, True)]
P(f"**噪声与重传。** 另传输 12 000 B（{unc8['segments']} 段），固定窗口 16，关闭按采样计算的等待与额外传播时延。"
  "未编码组测至 σ = 0.8，编码组测至 σ = 1.1。成功接收后逐字节比对。"
  f"σ = 0.8 时，未编码组重传 {unc8['retx']} 次，其中 NAK 触发 {unc8['retx_nak']} 次，超时触发 {unc8['retx_to']} 次。"
  f"编码组重传 {cod8['retx']} 次。两组完成时间分别为 {unc8['time']:.2f} s 和 {cod8['time']:.2f} s。")
P("数据帧与确认帧各经过两段链路。若每种帧在两段链路上的成功概率相同，且各次传输独立，"
  "则一次 DATA 及对应 ACK 都成功的概率约为 *p*_{DATA}² × *p*_{ACK}²。"
  "ACK 较短，通常与 DATA 的成功概率不同。累计确认还可以补偿部分 ACK 丢失，因此该式只估计单次往返。")
flow = TR["flow"]
if not flow or flow[-1][2] != 0 or flow[-1][3] != TR["flow_stats"]["acked"] or flow[-1][3] != 60:
    raise RuntimeError("流量控制曲线未覆盖最后一次数据确认")
zeros = [t for t, rwnd, *_ in flow if rwnd == 0]
zero_note = f"首次记录到零窗口的时刻为 {zeros[0]:.3f} s。" if zeros else "这次抽样未观察到零窗口。"
P("**流量控制。** 发送窗口设为 16 段，接收缓冲为 8 段。接收应用读完第 16～45 条消息后各暂停 80 ms。"
  f"{zero_note}接收窗口收窄时，累计确认的增长随之放慢。应用加快读取后，发送端恢复连续发送。"
  f"本次 60 条消息均通过内容校验，共发出 {TR['flow_stats'].get('probe', 0)} 次窗口探测，"
  f"另有 {TR['flow_stats'].get('retx', 0)} 次数据重传。采样线程每次休眠 3 ms，在接收和确认均完成后补测终态。"
  f"图 7 的最后一个采样点已确认 {flow[-1][3]} 段，仍在途 {flow[-1][2]} 段。")
FIGURE("f09_flow.png", "流量控制时序：接收端应用变慢时发送端被 rwnd 节流")

H2("4.2　信道编码：Hamming(7,4)")
P("Hamming(7,4) 码[[8]]把 4 个信息位编码为 7 位码字 [*p*_{1} *p*_{2} *d*_{1} *p*_{3} *d*_{2} *d*_{3} *d*_{4}]，码率 4/7，"
  "最小距离 3，可纠正任意 1 位错误。编码为 **c** = **d**·**G**（mod 2），接收端计算伴随式")
EQ(r"\mathbf{s} = \mathbf{H}\mathbf{r}^{T} \bmod 2,\qquad \mathbf{H} = \left[\begin{matrix}1&0&1&0&1&0&1\\0&1&1&0&0&1&1\\0&0&0&1&1&1&1\end{matrix}\right]")
P("单比特出错时，伴随式等于 **H** 对应的列，低位在前。16 个信息字各翻转 7 个位置，112 个用例全部恢复。"
  "多位同时出错时，译码器可能翻错位置，零伴随式也不能排除错误。实验采用 BPSK，每符号 16 个采样点。")
P("每点发送 20 万个信息位。译码前从每个接收码字抽取第 3、5、6、7 位，与原始信息逐位比较。"
  "记原有错误数为 *E*，其中被纠正的数量为 *F*，译码新引入的错误数为 *A*。残余错误数 *R* = *E* − *F* + *A*。"
  "纠正比例为 *F* / *E*，误码率净降幅为 1 − *R* / *E*。若 *E* 为零，两项记作“—”。")
FIGURE("f10_coding.png", "Hamming(7,4) 的信息位误码率、纠正效果、帧成功率与有效速率。对数轴不绘制零误码点")
rows8 = []
def percent_or_dash(x):
    return "—" if x is None else f"{x:.2%}"


for r in CO["bit"]:
    rows8.append([str(r["noise"]), str(r["info_err_before"]), str(r["corrected_info"]),
                  str(r["introduced_info"]), str(r["res_err"]), e(r["ber_before"]) if r["ber_before"] else "0",
                  e(r["ber_decoded"]) if r["ber_decoded"] else "0",
                  percent_or_dash(r["correct_rate"]), percent_or_dash(r["net_reduction"])])
TABLE("同一批信息位的译码前后对照（每点 200 000 bit）",
      ["σ", "原错 E", "纠正 F", "新增 A", "残余 R", "译码前 BER", "译码后 BER", "纠正比例", "净降幅"],
      rows8, [.8, 1.25, 1.25, 1.25, 1.25, 2.15, 2.15, 1.8, 1.7], size=8.4)
fr = {r["noise"]: r for r in CO["frame"]}
b9 = next(r for r in CO["bit"] if r["noise"] == .9)
f9 = fr[.9]
cross = next((r["noise"] for r in CO["frame"] if r["goodput_coded"] > r["goodput_uncoded"]), None)
P(f"σ = 0.9 时，{b9['info_err_before']} 个原有错误中纠正了 {b9['corrected_info']} 个，"
  f"另引入 {b9['introduced_info']} 个，最终剩余 {b9['res_err']} 个。"
  f"纠正比例为 {percent_or_dash(b9['correct_rate'])}，计入新增错误后 BER 净降 {percent_or_dash(b9['net_reduction'])}。"
  "未观测到残余错误的噪声点只代表本次样本。")
P(f"帧级实验在每个噪声点、每种设置下另发 {f9['frames']} 帧，每帧载荷 128 B。σ = 0.9 时，"
  f"无编码和有编码分别成功 {f9['success_uncoded']} 帧与 {f9['success_coded']} 帧，"
  f"有效速率由 {f9['goodput_uncoded']/1e3:.2f} 增至 {f9['goodput_coded']/1e3:.2f} kb/s。"
  f"σ = 0.4 时，编码开销使有效速率由 {fr[.4]['goodput_uncoded']/1e3:.2f} 降到 {fr[.4]['goodput_coded']/1e3:.2f} kb/s。"
  f"在这组离散噪声点中，σ = {cross} 首次观察到编码后有效速率更高。")

H2("4.3　多种调制方式的性能对比")
P("对 AWGN 信道下的相干检测，五种调制的理论误比特率[[9]]为")
EQ(r"P_b^{\mathrm{BPSK}} = P_b^{\mathrm{QPSK}} = Q\left(\sqrt{\frac{2E_b}{N_0}}\right),\quad P_b^{\mathrm{OOK}} = P_b^{\mathrm{BFSK}} = Q\left(\sqrt{\frac{E_b}{N_0}}\right),\quad P_b^{\mathrm{16QAM}} \approx \frac{3}{4}Q\left(\sqrt{\frac{4E_b}{5N_0}}\right)")
P("其中 OOK 的 *E*_{b} 取平均比特能量。仿真时让随机比特经调制后真正通过 `Cable`，按目标 *E*_{b}/*N*_{0} 反算 σ，"
  "每点累计至少 300 个错误或达到 30 万比特后停止。图 9(a) 保留原始测量点，理论值由上式计算。")
FIGURE("f11_modulation.png", "五种调制的误比特率：(a) 随 *E*_{b}/*N*_{0} 变化；(b) 相同发射幅度下随 σ 变化")
rows9 = []
for key, label, k, f, need in [("ask", "ASK (OOK)", 1, lambda x: Qf(math.sqrt(x)), 9.8),
                                ("fsk", "BFSK", 1, lambda x: Qf(math.sqrt(x)), 9.8),
                                ("bpsk", "BPSK", 1, lambda x: Qf(math.sqrt(2 * x)), 6.8),
                                ("qpsk", "QPSK", 2, lambda x: Qf(math.sqrt(2 * x)), 6.8),
                                ("qam16", "16QAM", 4, lambda x: 0.75 * Qf(math.sqrt(.8 * x)), 10.5)]:
    value = MOD["ber"][key][MOD["ebn0_db"].index(8)]
    rows9.append([label, str(k), e(f(10 ** .8), 2), e(value, 2), str(need), f"{k * 62.5:.1f}"])
TABLE("五种调制在 8 dB 下的 BER 对照，右列为 1 MHz、每符号 16 个采样点时的比特率",
      ["调制", "位/符号", "理论 BER", "实测 BER", "BER = 10^{−3} 所需 dB", "速率 (kb/s)"],
      rows9, [2.35, 1.6, 2.1, 2.1, 3.1, 2.35])
P("按相同的每比特能量比较，BPSK 与 QPSK 的理论 BER 相同。达到 10^{−3} 误码率时，相干 BFSK 和 OOK 约多需 3 dB。"
  "实际选用调制时，还需比较固定幅度参数和采样数下的表现。此时 QPSK 每符号携带两位，16QAM 携带四位，"
  "提高了比特率，也缩小了判决余量。图 10 给出了两个接收星座示例。")
FIGURE("f12_constellation.png", "QPSK 与 16QAM 的接收星座图", width=10.0)

H2("4.4　链路自适应调制编码")
th = AD["threshold"]
P("每块网卡从收到的前导码估计 SNR，按 0.3 的新样本权重做指数平滑。"
  "当两个方向的衰减和噪声参数相同，网卡可用反向估计选择发送方式，并在门限上增加 1 dB 余量。"
  "尚无估计时先用 BPSK + Hamming。每帧的 PHY 头携带方式标记，交换机可在出端口重新选择。")
P(f"标定采用每符号 16 个采样点、{AD['frame_bytes']} B 的 MAC 帧，各档在每个噪声点发送 120 帧。"
  "以实测帧成功率达到 95% 的最低采样 SNR 为门限，本轮测得 "
  + "，".join(f"{k} {v:+.1f} dB" for k, v in th.items()) + "。"
  "网络采用 16QAM、16QAM 加编码、QPSK、QPSK 加编码和 BPSK 加编码五档。")
FIGURE("f17_adaptive.png", "链路自适应。（a）六种配置的帧成功率（b）星型网络传输 20 KB 的用时与失败阶段")
tr = {(r["noise"], r["scheme"]): r for r in AD["transfer"]}
def fmt(row):
    if row["time"] is not None:
        return f"{row['time']:.2f} s"
    key = "connect_s" if row["phase"] == "connect" else "data_s"
    code = "C" if key == "connect_s" else "D"
    return f"{code} {row[key]:.1f} s"


P(f"表 10 的成功用时从建连后开始，到收齐 20 000 B 为止，随后逐字节核对。C 表示建连失败（上限 {AD['connect_timeout']} s），"
  f"D 表示数据阶段失败（上限 {AD['data_timeout']} s）。字母后的数字为失败阶段实际耗时。"
  "σ = 0.1 时四种方案交替测三轮，表中取中位数。其他噪声点各测一轮。")
TABLE("固定调制编码与自适应的传输时间（采样率 4 MHz）",
      ["σ", "固定 BPSK", "固定 BPSK+H", "固定 16QAM", "自适应", "H1 主要选择"],
      [[str(n), fmt(tr[(n, "固定 BPSK")]), fmt(tr[(n, "固定 BPSK+H")]), fmt(tr[(n, "固定 16QAM")]), fmt(tr[(n, "自适应")]),
        max(tr[(n, "自适应")]["mcs_used"], key=tr[(n, "自适应")]["mcs_used"].get).replace("QAM16", "16QAM")]
       for n in sorted({r["noise"] for r in AD["transfer"]})],
      [1.0, 2.3, 2.6, 2.5, 2.0, 3.2])
a9, b9 = tr[(.9, "自适应")], tr[(.9, "固定 BPSK+H")]
ad_ok = sum(r["time"] is not None for r in AD["transfer"] if r["scheme"] == "自适应")
P(f"自适应在 {ad_ok}/4 个噪声点完成传输。σ = 0.1 时，三轮交替测试中，"
  f"固定 BPSK 用时与自适应用时之比的中位数为 {AD['median_speedup']:.2f}。"
  f"H1 发送采样数降幅中位数为 {AD['median_sample_saving']:.1%}。成功组统计从握手到最终数据确认，含重传，排除 FIN。"
  "采样数刻画发送端占用信道的时间，程序实际用时还包含等待、运算和线程调度。")
mcs9 = "、".join(f"{name} {count} 次" for name, count in a9["mcs_used"].items())
P(f"σ = 0.9 时，H1 的自适应发送记录为 {mcs9}。自适应与固定 BPSK 加编码分别重传 "
  f"{a9['retx']} 和 {b9['retx']} 次。两种方式各测一次，无法仅凭这两个样本判定耗时差异的原因。")

H2("4.5　应用层：MFTP/1.0 文件传输协议")
P("基于自己的传输层，实现了一个 HTTP 风格的文本协议 MFTP（Mini File Transfer Protocol），用于在主机之间管理和传输文件。"
  "每个请求包含请求行、头部、空行与正文。解析器从请求行的两端取出方法和版本，保留路径中的空格。下面给出一个 PUT 请求及其响应。")
CODE("PUT /report.txt MFTP/1.0                 MFTP/1.0 201 Created\n"
     "User-Agent: mftp-cli                     Server: mftpd\n"
     "Connection: keep-alive                   Location: /report.txt\n"
     "Content-Length: 1980                     Content-Length: 0\n"
     "Content-SHA256: <SHA-256 of body>\n"
     "\n"
     "<文件内容>")
TABLE("MFTP 方法与状态码",
      ["方法", "语义", "成功响应", "错误响应"],
      [["LIST /", "列出文件名、大小、SHA-256 前 8 位", "200", "—"],
       ["GET /name", "下载文件", "200", "404 文件不存在，400 非法路径"],
       ["HEAD /name", "仅取文件大小与哈希", "200", "404"],
       ["PUT /name", "上传（新建或覆盖）", "201 / 200", "413 超过 256 KiB，400 非法路径"],
       ["DELETE /name", "删除文件", "204", "404"],
       ["ECHO /", "回显正文（连通性测试）", "200", "—"],
       ["其他方法", "—", "—", "405 Method Not Allowed"]],
      [2.6, 4.8, 2.2, 4.0], align="llll")
P("每个请求和响应各用一条带 EOM 边界的传输层消息。客户端可在同一连接上连续发送多个请求，收发双方用 Content-Length 和 Content-SHA256 检查正文。"
  "服务器读取和写入本地文件目录，支持含中文与空格的文件名。单次上传上限为 262 144 B，超限返回 413。"
  "表 12 记录了 σ = 0.5 时 H1 访问 H4 的结果。交互式客户端 `demos/mftp_shell.py` 可直接演示文件收发。")
TABLE("MFTP 请求序列（σ = 0.5）", ["请求", "响应", "响应正文长度"],
      [[r["request"], f"{r['code']} {r['reason']}", f"{r['body_len']} B"] for r in FN["mftp"]], [5.0, 4.6, 4.0], align="lll")

H2("4.6　并发处理")
P("每个交换机端口各有一个接收线程和一个发送线程。主机传输层使用独立的发送队列和定时器线程。"
  "MFTP 支持每连接一线程和串行两种服务方式。停止仿真时，等待中的收发操作被唤醒，延迟队列和传输线程随之退出。"
  "本节采用 4 MHz 采样率并模拟信号发送时延。")
FIGURE("f14_concurrency.png", "并发性能。（a）多主机同时发送（b）多客户端下载同一文件的用时中位数")
i4, i6 = CC["senders"].index(4), CC["client_counts"].index(6)
s6, q6 = CC["server"][i6], CC["server_serial"][i6]
six = [row for row in CC["server_trials"] if row["server"]["clients"] == 6]
ratios = [r["speedup"] for r in six]
verified = sum(pair[mode]["verified"] for pair in CC["server_trials"] for mode in ("server", "server_serial"))
P("**交换机。** 各主机在同一时刻开始发送，每台连续发 20 条消息。以四台为例，"
  f"多线程交换机交付 {CC['concurrent'][i4]:.1%}，单访问交换机交付 {CC['blocking'][i4]:.1%}。"
  "单访问模式在忙时丢弃其他端口到达的帧，多线程模式将这些帧排队等待出口。第 3.4 节另测了更长的突发。")
P("**文件服务器。** 每条链路增加 30 ms 传播时延，客户端窗口为 4 段。1、2、4、6 个客户端各下载同一份 6 000 B 文件，"
  f"两种模式交替测三轮，共 {verified} 次下载通过逐字节核验。计时从启动客户端到所有连接关闭。"
  f"六客户端并发用时中位数为 {s6:.2f} s，串行用时中位数为 {q6:.2f} s。"
  f"逐轮计算串行与并发的用时比，范围为 {min(ratios):.2f}～{max(ratios):.2f}，中位数为 {CC['server_speedup'][i6]:.2f}。"
  "并发允许其他连接利用等待确认的时间，但所有响应仍共享服务器的出口链路。")

H2("4.7　无线通信：瑞利衰落、分集与 MIMO")
H3("（1）接入网络协议栈的无线链路")
P("在三台主机与一台交换机构成的星型网络中，H1 向 H3 发送，每段链路均使用同一类线路。"
  "在 H2 检查有无误投。交换机对收到的波形同步、解调和验帧，再重新调制，经下行信道向 H3 转发。")
P("**接收分集。** 每次突发抽取独立的瑞利幅度，归一化至平均功率 1，相位简化为 0 或 π。"
  "各支路信号分别经过 `Cable` 衰减和加噪。物理层用前导码估计支路增益，按最大比合并（MRC）后解调。")
P("**双发双收波束成形。** `EigenBeamformingCable` 每个突发抽取一次 2×2 复瑞利信道矩阵 **H**，"
  "假设两端已知当前信道。对 **H** 做奇异值分解，发端用单位右奇异向量 **v**_{1} 预编码单路波形，保持总发射功率。"
  "每根接收天线的同相、正交分量分别经课程 `Cable` 加噪和衰减。接收端用 **u**_{1} 合并并取实部，再交给原 PHY。"
  "忽略噪声和线路衰减时，等效增益为最大奇异值。模型未计入获取信道矩阵的开销。")
FIGURE("f16_wireless_net.png", "H1 经交换机到 H3 的交付率，每点发送 150 帧，每帧载荷 128 B", width=11.6)
dl = WN["delivery"]
i5 = WN["noises"].index(.5)
wt = WN["transport"]
P(f"σ = 0.5 时，普通有线链路交付 {dl['AWGN Cable'][i5]:.1%}，瑞利衰落单支路交付 {dl['Rayleigh 1 rx'][i5]:.1%}，"
  f"两支路、四支路 MRC 分别交付 {dl['Rayleigh 2 rx MRC'][i5]:.1%} 和 {dl['Rayleigh 4 rx MRC'][i5]:.1%}，"
  f"2×2 SVD 波束成形交付 {dl['2x2 SVD'][i5]:.1%}。这里统计两段链路均成功且目的主机收到正确内容的比例。")
P(f"在 σ = 0.4 下，四种无线配置分别传输 20 000 B，{sum(r['ok'] for r in wt.values())} 组内容一致。"
  f"单支路、两支路 MRC、四支路 MRC、2×2 SVD 的重传次数依次为 {wt['Rayleigh 1 rx']['retx']}、"
  f"{wt['Rayleigh 2 rx MRC']['retx']}、{wt['Rayleigh 4 rx MRC']['retx']}、{wt['2x2 SVD']['retx']}。")
H3("（2）多天线技术的符号级分析")
P("为比较发端波束成形和空间复用，另做复基带符号级仿真（不经过网络）。*N*_{t} 发 *N*_{r} 收的块衰落信道为")
EQ(r"\mathbf{y} = \mathbf{H}\mathbf{x} + \mathbf{n},\qquad H_{ij} \sim \mathcal{CN}(0,1),\quad \mathbf{n} \sim \mathcal{CN}(\mathbf{0}, N_0\mathbf{I})")
P("每块 64 个 BPSK 符号内 **H** 不变，接收端已知 **H**，总发射功率归一化为 1，每点 6 000 个衰落块。比较的方案有：SISO；1×2、1×4 最大比合并（MRC，"
  "合并权 **h**^{H}/‖**h**‖）；2×1 发端最大比传输（MRT，预编码 **h**^{H}/‖**h**‖）；2×2 特征波束成形（对 **H** 做 SVD，"
  "发端用 **v**_{1} 预编码、收端用 **u**_{1} 合并，等效增益为最大奇异值 σ_{1}）；以及 2×2 空间复用加迫零检测（每次信道使用发送两路独立符号）。"
  "遍历容量按[[10]]计算：")
EQ(r"C = \mathbb{E}\left[\log_2\det\left(\mathbf{I}_{N_r} + \frac{\mathrm{SNR}}{N_t}\mathbf{H}\mathbf{H}^{H}\right)\right]")
FIGURE("f15_wireless.png", "多天线技术：(a) 瑞利衰落下各方案的误比特率；(b) MIMO 遍历容量")
B10 = {k: v[WS["snr_db"].index(10)] for k, v in WS["ber"].items()}
c44, c11, c12 = (WS["capacity"][key][WS["capacity_snr_db"].index(30)] for key in ("4x4", "1x1", "1x2"))
P(f"由图 14(a)，在 10 dB 时 SISO 瑞利信道误码率为 {e(B10['siso'])}，远高于 AWGN，且曲线每 10 dB 只下降约一个数量级（分集阶数 1）。"
  f"1×2 MRC 降到 {e(B10['mrc2'])}，1×4 MRC 降到 {e(B10['mrc4'])}，斜率分别对应分集阶数 2 和 4。"
  f"2×1 MRT 与 1×2 MRC 在理论上等价（等效增益都是 ‖**h**‖²），仿真值 {e(B10['mrt2'])} 与 {e(B10['mrc2'])} 一致。"
  f"2×2 特征波束成形同时利用发端和收端天线，分集阶数为 4，误码率 {e(B10['eig2x2'])}，与 1×4 MRC 接近。2×2 空间复用加 ZF 每路只有一半功率、"
  f"分集阶数为 *N*_{{r}} − *N*_{{t}} + 1 = 1，误码率 {e(B10['smux2x2_zf'])}，反而高于 SISO，这里的双流增益只表示每次信道使用的符号数翻倍。容量方面（图 14b），30 dB 时 4×4 为 {c44:.1f} bit/s/Hz，"
  f"约为 1×1（{c11:.1f} bit/s/Hz）的 {c44 / c11:.1f} 倍，接近 min(*N*_{{t}}, *N*_{{r}}) = 4 倍的复用增益；1×2 只比 1×1 多约 {c12 - c11:.1f} bit/s/Hz（阵列增益）。")

# ============================================================ 5 测试与复现
H1("5　测试与复现")
P(f"本次运行 `tests/run_tests.py` 的 {N_TESTS} 项测试全部通过。覆盖 112 种 Hamming 单比特错误、"
  "满载帧的逐位翻转、非整字节比特流、最大分片长度、重复片与编号回绕、星型与级联转发、生成树防环、"
  "有丢帧时的可靠传输、零窗口流控、应用文件收发及 2×2 波束成形。")
P("**关闭与确认。** 单独丢弃最后一帧或返回的 ACK，首次关闭在确认前超时，恢复链路再关闭时，接收应用均只收到一份消息。"
  "阻塞第 53 段的 ACK 时，接收端已收齐 6 000 B，发送端等待确认后才输出 53/53。流控演示另确认 8/8。")
rows13 = []
for label, group in ACK_GROUPS:
    complete = [r for r in group if r.get("phase", "complete") == "complete"]
    rows13.append([label, str(len(group)), str(len(complete)),
                   f"{sum(r['segments'] for r in complete):,}", f"{sum(r['acked'] for r in complete):,}"])
TABLE("传输实验的逐段确认结果（段数仅统计成功传输）",
      ["实验", "总次数", "成功次数", "新发数据段", "已确认数据段"],
      rows13, [4.0, 1.9, 2.1, 2.7, 2.9])
P(f"表 13 中 {len(ACK_RUNS)} 次成功传输的 {ACK_TOTAL:,} 个新发数据段均获确认。统计排除重传副本和 FIN。"
  "固定方案的建连和数据超时计入总次数，具体条件见表 10。")
CODE("python -m pip install -r requirements.txt\n"
     "python tests/run_tests.py --save\n"
     "python demos/demo_level1.py --step\n"
     "python demos/demo_level2.py --step\n"
     "python demos/demo_level3.py transport coding app\n"
     "python demos/demo_level3.py wireless\n"
     "python demos/mftp_shell.py --noise 0.5\n"
     "python experiments/run_all.py\n"
     "python tests/check_results.py")
P("八项实验分别在独立进程运行。`EE315_SEED` 设置公共初始种子，功能实验使用 315，编码实验的信息位使用 11，"
  "无线网络使用 11，自适应标定使用 7。设备使用独立随机源，课程 `Cable` 的噪声来自 NumPy 全局随机流。"
  "多线程调度会改变各链路取样的先后次序。时间相关结果还会受操作系统和机器负载影响，因此配对比较按轮计算比值再取中位数。")
P("实验数据写入 `results`，配套图片写入 `figures`。报告和演示文稿的生成方法见 README。")

# ============================================================ 6 总结
H1("6　总结")
P(f"本次测试中，{L1d['bitstream']['n_bits']} 位非整字节比特流正确恢复，{L1d['long']['bytes']} B 消息分为 "
  f"{L1d['long']['frames']} 片后正确重组。交换机可以根据源地址学习端口，未知目的时泛洪，学习后定向转发。"
  "多个来源同时发送时，出口队列容量和发送节奏共同影响交付。")
P(f"在 8 KB 双链路实验中，窗口 16 的吞吐是停等的 {w[4]['goodput']/w[0]['goodput']:.2f} 倍。"
  f"σ = 0.9 的单链路帧实验中，Hamming 编码将成功率从 {f9['fsr_uncoded']:.1%} 提高到 {f9['fsr_coded']:.1%}。"
  f"六个客户端同时下载时，串行与并发用时比的中位数为 {CC['server_speedup'][i6]:.2f}。"
  "这些数字对应不同实验，不能相乘推算端到端增益。")
P("本实现按接收缓冲做流量控制，尚未根据网络拥塞动态调节发送窗口。"
  "无线网络已接入多支路接收与 2×2 单流波束成形，仍假设理想的信道状态信息。"
  "双流空间复用和遍历容量仅在符号级比较，未计入实际帧头和协议开销。")

# ============================================================ References
p = cell.add_paragraph(); pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 10, 4, 1.2, keep=True)
r = p.add_run("参考文献"); set_font(r, 12, True, cn=HEAD_CN)
REFS = [
    "R. H. Barker, “Group synchronizing of binary digital systems,” in Communication Theory, W. Jackson, Ed. London, U.K.: Butterworths, 1953, pp. 273–287.",
    "IEEE Standard for Ethernet, IEEE Std 802.3-2018, 2018.",
    "C. E. Shannon, “A mathematical theory of communication,” Bell Syst. Tech. J., vol. 27, no. 3, pp. 379–423, 1948.",
    "J. F. Kurose and K. W. Ross, Computer Networking: A Top-Down Approach, 8th ed. Hoboken, NJ, USA: Pearson, 2021.",
    "V. Jacobson, “Congestion avoidance and control,” in Proc. ACM SIGCOMM, 1988, pp. 314–329.",
    "V. Paxson, M. Allman, J. Chu, and M. Sargent, “Computing TCP’s retransmission timer,” IETF RFC 6298, 2011.",
    "P. Karn and C. Partridge, “Improving round-trip time estimates in reliable transport protocols,” in Proc. ACM SIGCOMM, 1987, pp. 2–7.",
    "R. W. Hamming, “Error detecting and error correcting codes,” Bell Syst. Tech. J., vol. 29, no. 2, pp. 147–160, 1950.",
    "J. G. Proakis and M. Salehi, Digital Communications, 5th ed. New York, NY, USA: McGraw-Hill, 2008.",
    "D. Tse and P. Viswanath, Fundamentals of Wireless Communication. Cambridge, U.K.: Cambridge Univ. Press, 2005.",
]
for i, ref in enumerate(REFS, 1):
    p = cell.add_paragraph()
    pfmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, None, 0, 1, 1.15, left=0.8, hanging=0.8)
    p.paragraph_format.keep_with_next = i < len(REFS)
    r = p.add_run(f"[{i}]\t{ref}"); set_font(r, 9)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(0.8))

# ============================================================ Experience
exp = tbl.cell(2, 0)
eps = exp.paragraphs
for p in eps[1:]:
    p._element.getparent().remove(p._element)
cell = exp
ITEM("1.", "**同步。** 载荷中也可能出现前导码。我们先寻找最早出现的强峰，再在局部窗口定位帧头，避免误选靠后的峰值。")
ITEM("2.", "**长消息与小窗口。** 长消息尚未收齐时，已经按序到达的分段转入拼装缓冲。这样即使接收窗口小于整条消息，剩余分段也能继续进入。")
ITEM("3.", "**计时和确认。** 从入队开始计时可能让尚未发送的段提前重传。我们在交给 MAC 时启动定时器，并跳过排队期间已确认的段。接收端先交付、发送端后收齐确认，因此分开记录交付时间与最终统计。")
ITEM("4.", "**并发核验。** 只数消息条数会把重复算作成功。我们逐条检查来源、序号和正文，等待每个客户端返回并记录失败原因，实验结束时回收线程。")
ITEM("5.", "**纠错效果。** 校验位也可能出错，译码还可能引入新错。跟踪同一批信息位后，才能分别计算原错纠正比例和最终误码率的净降幅。")


def paginate_results():
    """模板的正文是一个合并单元格。按内容分行，避免 Word 拆开图注、表格和代码块。"""
    row = tbl.rows[1]._tr
    body = row.tc_lst[0]
    parts = list(body)[1:]  # 第一项为 tcPr
    for part in parts:
        body.remove(part)
    for height in row.trPr.findall(qn("w:trHeight")):
        row.trPr.remove(height)
    row.trPr.append(OxmlElement("w:cantSplit"))
    # 保留模板的外边框与分区边框，正文内部的子行不画横线。
    inside = tbl._tbl.tblPr.find("w:tblBorders/w:insideH", namespaces=tbl._tbl.nsmap)
    inside.set(qn("w:val"), "nil")
    groups, block = [], []
    for part in parts:
        block.append(part)
        if part.tag == qn("w:tbl"):  # 表格后保留空段落
            continue
        keep = part.find("w:pPr/w:keepNext", namespaces=part.nsmap)
        if keep is not None:
            keep.getparent().remove(keep)  # 已经合为同一行，无需再串联下一行
            continue
        groups.append(block)
        block = []
    if block:
        groups.append(block)
    for i, group in enumerate(groups):
        new_row = copy.deepcopy(row)
        tc = new_row.tc_lst[0]
        for edge, hide in (("top", i > 0), ("bottom", i < len(groups) - 1)):
            if hide:
                border = tc.tcPr.find("w:tcBorders/w:" + edge, namespaces=tc.nsmap)
                border.set(qn("w:val"), "nil")
        tc.extend(group)
        row.addprevious(new_row)
    row.getparent().remove(row)


paginate_results()
doc.save(OUT)
print("saved", OUT)
