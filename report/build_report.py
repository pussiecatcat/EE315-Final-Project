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
    with open(os.path.join(ROOT, "results", name)) as f:
        return json.load(f)


SH, CO, TR, CC = J("shannon.json"), J("coding.json"), J("transport.json"), J("concurrency.json")
FN, AD, WN = J("functional.json"), J("adaptive.json"), J("wireless_net.json")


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

tbl = doc.tables[0]
cell = tbl.cell(1, 0)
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
    pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 10, 4, 1.2)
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
    return _xslt(etree.fromstring(mml)).getroot()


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
    tblPr.append(b)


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
        cs = OxmlElement("w:cantSplit"); trPr.append(cs)
    sp = cell.add_paragraph(); pfmt(sp, None, 0, 0, 2, 1.0)
    return TABN[0]


def CODE(text, size=8.5):
    for ln in text.split("\n"):
        p = cell.add_paragraph()
        pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 0, 0, 1.05, left=0.3)
        pPr = p._element.get_or_add_pPr()
        shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), "F2F2F2")
        pPr.append(shd)
        r = p.add_run(ln if ln else " "); set_font(r, size, cn=BODY_CN, latin=MONO)
    sp = cell.add_paragraph(); pfmt(sp, None, 0, 0, 2, 1.0)


def Qf(x):
    return 0.5 * math.erfc(x / math.sqrt(2))


# ============================================================ Objective
P("本项目在课程提供的 `Cable` 信道模型（指数衰减 + 加性高斯白噪声）之上，从零实现一个分层的网络通信系统，"
  "目标是让应用数据完整经历“比特 → 调制波形 → 信道 → 解调 → 比特 → 数据”的全过程，并逐层加入差错控制、寻址交换、"
  "可靠传输和应用协议。具体目标如下：")
ITEM("（1）", "**Level 1 点对点通信**：实现比特流生成、调制、解调与数据恢复，支持长消息分片，具备差错检测能力；"
     "测量不同噪声下的传输速率并与香农容量比较。")
ITEM("（2）", "**Level 2 多主机通信**：以星型拓扑（中心交换机）连接多台主机，设计寻址与帧头格式，实现交换机的转发逻辑，"
     "支持多台主机同时发送；多台交换机互连时用生成树协议防止环路。")
ITEM("（3）", "**Level 3 扩展功能**：在 Level 2 网络上实现传输层可靠传输、Hamming 信道编码、HTTP 风格的应用层协议、"
     "多种调制方式的对比与链路自适应调制编码、多线程并发处理，以及接入网络的无线衰落信道与多天线分集。")
P("全部代码用 Python 3.9.6 编写，协议栈仅依赖 NumPy 2.0.2（绘图另用 Matplotlib 3.9.4），调制解调与各层协议均为自行实现。"
  "本报告中的所有结果都来自软件仿真（`Cable` 本身即软件信道模型），文中“实测”指在仿真中实际运行并统计得到的数值，"
  "以区别于理论公式计算值。所有表格和插图的数据都由 `experiments/` 中固定随机种子的脚本生成并保存在 `results/` 中。")

cell._tc.append(res_label_xml)

# ============================================================ 1 总体设计
H1("1　系统总体设计")
H2("1.1　分层结构")
P("系统按“物理层—链路层—交换—传输层—应用层”分层（图 1）。主机实现完整协议栈；交换机只实现物理层和链路层，"
  "对每帧做解调、CRC 校验、查表后重新调制转发（存储转发，相当于信号再生）。每条物理链路由两根 `Cable` 实例组成全双工线路，"
  "任何比特都必须经过 `Cable.transmit()`：把 `Cable.transmit` 替换为只输出噪声后，网络中任何消息都无法送达，连接也无法建立，"
  "说明不存在绕过信道的数据通路。各模块与代码文件的对应关系见表 1。")
FIGURE("f01_arch.png", "系统分层结构（以 H1 经交换机与 H3 通信为例）", width=11.0)
mods = [("netsim/phy.py", "物理层", "5 种调制解调、FFT 帧同步、增益/SNR 估计、PHY 头、MRC 合并、MCS 表"),
        ("netsim/coding.py", "物理层", "CRC-32、CRC-8、Hamming(7,4) 编译码"),
        ("netsim/mac.py", "链路层", "MAC 帧格式、分片与重组、整条消息 CRC"),
        ("netsim/network.py", "链路层/交换", "线路、网卡、主机、交换机、生成树、链路自适应、拓扑"),
        ("netsim/transport.py", "传输层", "连接管理、选择重传、ACK/NAK、RTO、流量控制、RST"),
        ("netsim/app.py", "应用层", "MFTP/1.0 服务器与客户端"),
        ("netsim/wireless.py", "扩展", "衰落线路与多支路接收、MIMO 符号级仿真与容量")]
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
       ["传输层", "窗口 8、接收缓冲 32 段、初始 RTO 0.3 s", "MSS = 128 − 14 = 114 字节"],
       ["随机种子", "实验 2024，功能性实验与演示 315", "可用 EE315_SEED / --seed 修改"]],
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
CODE("[随机空闲] [前导码 26 bit] [PHY 头 32 bit -> Hamming(7,4) -> 56 bit] [载荷 = MAC 帧] [随机空闲]")
P("前导码由两个 Barker-13 码[[1]]拼接，固定用 BPSK 调制，其自相关旁瓣很低，适合定位。接收端用 FFT 在整段接收信号上计算"
  "与前导码波形 *p* 的互相关，因此帧前有任意长的空闲或噪声都能找到帧（实测在帧前加 5 000 个噪声采样仍能正确接收）。"
  "由于载波使相邻采样的相关值也接近峰值，同步取“最早超过 0.7 倍最大值的位置之后一个前导码长度内的局部最大值”作为帧起点 *k*^{*}，"
  "这样即使载荷中恰好含有与前导码相同的比特图案也不会误同步。随后用最小二乘估计信道增益和信噪比：")
EQ(r"k^{*} = \mathrm{arg\,max}_{k}\left|\sum_{n} r[k+n]\,p[n]\right|,\qquad \hat{g} = \frac{\sum_n r[k^{*}+n]\,p[n]}{\sum_n p[n]^2}")
P("其中 *ĝ* 包含符号（相位反转时为负），用于 ASK/16QAM 的幅度归一化；SNR 估计为 *ĝ*²·mean(*p*²) 与残差 *r* − *ĝp* 的功率之比。"
  "若归一化相关系数低于 0.3 则判为无信号。PHY 头包含载荷长度（16 bit）、调制方式（4 bit）、编码标志（1 bit）、"
  "末字节补位数（3 bit）与 CRC-8（8 bit），始终用最鲁棒的 BPSK + Hamming 发送，因此每一帧都可以独立选择载荷的调制和编码方式"
  "（类似 IEEE 802.11 的 SIGNAL 域），这是第 4.4 节链路自适应的基础。"
  f"图 3 是 σ = 0.3 时的一个实际突发；第 2.5 节的端到端测试中，{L1d['bitstream']['n_bits']} bit 随机比特流"
  f"在实测 SNR {L1d['bitstream']['snr_db']:.1f} dB 下以 {L1d['bitstream']['errors']} 个比特错误恢复，"
  f"增益估计 {L1d['bitstream']['gain']:.3f}（理论 0.905）。")
FIGURE("f02_burst.png", "一个 BPSK 突发的发送与接收波形及其结构")
H2("2.4　MAC 帧、差错检测与分片")
P("MAC 帧格式见表 3，头部 9 字节、尾部 CRC-32。CRC-32 采用 IEEE 802.3 多项式[[2]]（反射形式 0xEDB88320），覆盖头部和载荷，"
  "自行实现的查表算法与 `zlib.crc32` 的结果一致（由单元测试核对）。接收端 CRC 校验失败则直接丢弃该帧，"
  "保证上层不会收到错误数据。")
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
  "整条消息 CRC 是在独立审查中补上的：原设计只靠每帧 CRC，若 MSGID 回绕后旧消息丢了一片、新消息恰好用了同一 MSGID，"
  "两条消息的分片会被拼成一条且每帧 CRC 都能通过；现在这种情况会被整条消息 CRC 拦截，同时 MSGID 扩为 16 位、"
  "同一键上出现重复分片序号或分片数不一致时也会丢弃旧残片重新开始。单条消息最长 255 × 128 − 4 = 32 636 字节。")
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
P(f"实测 BER 与理论值吻合，例如 σ = 0.8 时实测 {e(r8['ber'])}、理论 {e(r8['ber_theory'])}；帧成功率也与 (1 − *P*_{{b}})^{{{nb}}} 一致"
  f"（{r8['success'] * 100:.1f}% 对 {r8['success_theory'] * 100:.1f}%）。由于每帧有 {nb} bit，比特误码率达到 10^{{−3}} 量级时几乎每帧都有错。"
  "关键在于：所有含错误比特的帧都被 CRC-32 检出并丢弃（表中“CRC 检出帧”与“成功”之和等于 200），没有错误数据被交付给上层；"
  "被丢弃的帧由第 4 节的信道编码和传输层重传找回。注意此处 SNR 是每个采样点的信噪比，"
  "每比特由 16 个采样点相关累积，相干处理增益为 10lg(16/2) ≈ 9 dB，所以每采样 SNR 为负时仍能可靠通信。")
H2("2.6　传输速率与香农容量的比较")
P("每个实数采样点是一个自由度，采样率 *f*_{s} 对应的奈奎斯特带宽为 *B* = *f*_{s}/2，香农容量[[3]]为")
EQ(r"C = B\log_2(1+\mathrm{SNR}) = \frac{f_s}{2}\log_2(1+\mathrm{SNR})")
P("其中 SNR 用 `Cable.get_signal_stats()` 测得的每采样信噪比（由 dB 换算为线性值）。对每个噪声水平，实验尝试 3 种调制（BPSK/QPSK/16QAM）"
  "× 4 种 *N*（32/16/8/4）× 有无 Hamming 编码共 24 种配置，每种真实发送 25 个 128 字节载荷的 MAC 帧（含前导码、PHY 头、空闲和 CRC），"
  "以“成功交付的载荷比特数 ÷ 占用的信道时间”为有效速率，取 24 种配置中的最大值。结果见图 4 和表 5。")
FIGURE("f05_shannon.png", "不同噪声下的实测有效速率与香农容量（*f*_{s} = 1 MHz）")
rows5 = []
for r in SH:
    rows5.append([f"{r['noise']}", f"{r['snr_db']:.1f}".replace("-", "−"), f"{r['capacity'] / 1e3:.0f}",
                  f"{r['best'] / 1e3:.1f}", r["best_cfg"].replace("/raw", "").replace("/H74", " + Hamming").replace("/", " "),
                  f"{r['best'] / r['capacity'] * 100:.0f}%"])
TABLE("各噪声水平下的最优配置与效率",
      ["σ", "SNR (dB)", "容量 (kb/s)", "最优速率 (kb/s)", "最优配置", "效率"], rows5, [1.2, 1.8, 2.2, 2.6, 4.2, 1.6])
best = max(r["best"] for r in SH)
effs = [r["best"] / r["capacity"] for r in SH if r["best"] > 0]
P("实测速率随 SNR 的变化趋势与香农曲线一致，且所有点都低于容量：高 SNR 时 16QAM、*N* = 4 最优，低 SNR 时退到 BPSK 加 Hamming 编码并增大 *N*。"
  f"在 SNR ≈ −7～27 dB 的范围内效率为容量的 {min(effs) * 100:.0f}%～{max(effs) * 100:.0f}%，σ = 2.0（SNR ≈ −10 dB）时所有配置都无法交付。"
  "差距可以定量解释：")
ITEM("（1）", "**载波限制符号率**：通带调制要求每符号至少 4 个采样点，符号率最高 *f*_{s}/4；即使 16QAM 每符号 4 bit，"
     "原始速率上限也只有 1 bit/采样 = 1 Mb/s，而 27 dB 时容量约 4.4 Mb/s。")
ITEM("（2）", f"**帧开销**：16QAM、*N* = 4 时一帧占前导码 104 + PHY 头 224 + 载荷 {nb} + 平均空闲约 16 个采样，"
     f"有效载荷 1 024 bit，速率 ≈ 1 024/{104 + 224 + nb + 16} μs ≈ {1024 / (104 + 224 + nb + 16):.3f} Mb/s，与实测最高 {best / 1e3:.0f} kb/s 一致。")
ITEM("（3）", "**编码远离容量**：未编码 BPSK 达到 *P*_{b} = 10^{−4} 需要 *E*_{b}/*N*_{0} ≈ 8.4 dB，而香农极限为 −1.6 dB；"
     "硬判决 Hamming(7,4) 的编码增益只有 1 dB 量级，所以低 SNR 区仍有约 10 倍差距。")
P("说明：本节的“最优配置”是离线遍历的结果；在网络中按链路 SNR 实时选择调制编码的协议见第 4.4 节。")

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
  "帧头中的 MSGID/FRAGIDX/FRAGCNT 支持任意长度消息分片，CRC-32 在交换机和目的主机各校验一次。")
H2("3.3　交换机的转发逻辑")
P("交换机为每个端口运行一个接收线程，对收到的每个突发执行：")
ITEM("①", "解调并做 CRC-32 校验，坏帧直接丢弃；生成树 BPDU 交给控制平面处理；入端口处于阻塞状态时丢弃数据帧；")
ITEM("②", "**学习**：在转发表中记录“源地址 SRC 位于入端口”，表项 300 s 未刷新则老化删除；")
ITEM("③", "**查表**：DST 为广播或表中没有 DST 时，泛洪到除入端口外所有处于转发状态的端口；DST 位于入端口时过滤（丢弃）；否则单播到对应端口；")
ITEM("④", "把帧放入目的端口的输出队列（容量 256），由该端口的发送线程重新调制后发出（固定模式沿用入帧的调制编码，自适应模式按出端口链路重新选择）。")
P("交换机采用存储转发：每一跳都把模拟信号恢复成比特再重新生成波形，噪声不会沿路径累积，"
  "代价是每一跳都可能因误码丢帧，两跳的帧成功率约为单跳的平方。")
H3("生成树协议（简化 IEEE 802.1D）")
P("没有生成树时，三台交换机成环会让一个广播帧无限循环（独立审查中实测 3 s 内转发超过 9 000 帧）。"
  "网络中有多台交换机时，各交换机每 0.1 s 在每个端口发送 BPDU =（根桥 ID，到根代价，本桥 ID，端口号），BPDU 与数据帧一样调制后经过 `Cable`。"
  "收到 BPDU 后，以向量（根桥, 代价 + 1, 发送桥, 发送端口）最优的端口为根端口；"
  "若本桥向某网段通告的向量优于从该端口收到的向量（或从未收到 BPDU，例如接主机的端口），该端口为指定端口；其余端口阻塞。"
  "启动后 0.6 s 内各端口只收发 BPDU，之后按角色进入转发或阻塞状态，`Network.start()` 等待 1 s 收敛后才让主机开始通信。")
H2("3.4　多主机同时发送")
os_ = CC["oversubscription"]
P("每条链路是全双工的独立线路，多台主机可以同时向交换机发送而不会在信道上冲突；交换机每个端口有独立的接收线程，"
  "多个入端口的帧可以并行解调和查表；去往同一目的端口的帧在该端口的输出队列中排队，按顺序发出。"
  "交换机另提供 `concurrent=False` 模式作为对照：设备处理一帧时，其他端口到达的帧被直接丢弃，即题目描述的“不支持多路访问”的中心设备（第 4.6 节比较二者）。"
  "需要说明的是，多个入口同时发往同一出口时，出口链路被超额订阅：3 台主机各连发 200 条消息到 H4 时，"
  f"RAW 方式（无重传）只交付 {os_['raw']['delivered'] * 100:.0f}%，交换机输出队列溢出丢弃 {os_['raw']['queue_drop']} 帧；"
  f"改用传输层后交付 {os_['transport']['delivered'] * 100:.0f}%、队列丢弃 {os_['transport']['queue_drop']} 帧，"
  "因为滑动窗口自动限制了在途数据量。所以“同时发送全部交付”的结论只对不超过出口容量的负载或使用传输层时成立。")
H2("3.5　运行结果")
P("`demos/demo_level2.py` 的关键日志节选如下，各场景的结果（由 `exp_functional.py` 生成）汇总于表 6。")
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
TABLE("Level 2 各场景的运行结果（σ = 0.2）", ["场景", "交换机行为", "结果"], rows6, [4.4, 5.0, 4.2], align="lll")
P("结果表明：地址能正确区分主机，交换机通过自学习在第一次通信后就不再泛洪，多台主机同时发送时消息互不干扰，"
  "跨两台交换机的多跳转发正常；成环时生成树阻塞了一个冗余端口，广播只被转发一次，不再产生广播风暴。"
  "独立审查中还对 4 台主机的全部 12 种源/目的组合各发 3 条，36 条全部送达且没有串包。")

# ============================================================ 4 Level 3
H1("4　Level 3：扩展功能")
H2("4.1　传输层：可靠传输协议")
H3("（1）设计")
P("传输层协议（RTP）运行在 MAC 的 PROTO = 0x06 上，段头 14 字节（表 7）。连接由（本地端口，对端地址，对端端口）唯一标识，"
  "用 SYN / SYN-ACK 建立，用 FIN / FIN-ACK 关闭，控制段丢失时按 RTO 重发；向未监听的端口发 SYN 时对端回 RST，"
  "`connect` 立即失败（约 10 ms，而不是等 10 s 超时）。临时端口 100～254 全部占用时 `connect` 直接报错。"
  "数据按段编号，每段装进一个 MAC 帧（MSS = 114 字节），一条应用消息的最后一段带 EOM 标志，接收端按消息交付。")
TABLE("传输层段头格式",
      ["字段", "长度", "含义"],
      [["SPORT / DPORT", "1 B / 1 B", "源 / 目的端口"],
       ["FLAGS", "1 B", "SYN、ACK、FIN、NAK、EOM、DATA、PROBE、RST"],
       ["SEQ", "4 B", "数据段序号；ACK 段中为被单独确认的序号"],
       ["ACK", "4 B", "累计确认：小于该值的段均已收到"],
       ["RWND", "2 B", "接收端剩余缓冲（段），用于流量控制"]],
      [3.4, 2.4, 7.8], align="lll")
P("可靠传输采用**选择重传**滑动窗口[[4]]：")
ITEM("（a）", "**ACK**：接收端对每个数据段回 ACK，SEQ 字段给出该段序号（选择确认），ACK 字段给出累计确认，丢失的 ACK 可由后续累计确认弥补；乱序段先缓存，补齐后按序交付。")
ITEM("（b）", "**NAK**：接收端发现缺口（收到的序号大于期望值）时立即对期望序号发 NAK；发送端若该段距上次发送已超过一个 SRTT，立即重传（快速重传）。")
ITEM("（c）", "**超时重传**：每段独立计时。RTT 按 Jacobson/Karels 算法[[5]][[6]]估计，只用未重传过的段采样（Karn 规则[[7]]）：")
EQ(r"\mathrm{RTTVAR} \leftarrow \tfrac{3}{4}\mathrm{RTTVAR} + \tfrac{1}{4}\left|\mathrm{SRTT}-R\right|,\quad \mathrm{SRTT} \leftarrow \tfrac{7}{8}\mathrm{SRTT} + \tfrac{1}{8}R,\quad \mathrm{RTO} = \mathrm{SRTT} + 4\,\mathrm{RTTVAR}")
P("RTO 限制在 [0.05, 1] s；第 *m* 次重传的超时为 RTO·2^{min(m−1, 2)}，即**有界**指数退避（详见 Experience 第 3 条）。")
ITEM("（d）", "**流量控制**：接收端通告 rwnd = 接收缓冲容量 − 乱序缓存段数 − 已完成但应用未读的段数，发送端有效窗口为 min(window, rwnd)；"
     "rwnd = 0 时发送端停止发送，并每隔一个 RTO 发一个不带数据、不占序号的 PROBE 段，接收端收到后回复当前窗口；"
     "应用读走数据使窗口重新打开时，接收端也主动发送窗口更新。PROBE 不计入重传，因此无噪声时流控场景的重传次数为 0。")
H3("（2）结果")
w = TR["window"]
P("**窗口大小**：为体现传播时延，令线路按 *f*_{s} = 4 MHz 模拟发送时延（每个数据帧约 4.5 ms），每条链路再加 10 ms 传播时延，"
  "传输 8 KB（70 段，两跳）。结果见图 6(a)：窗口为 1（即停等协议）时吞吐 "
  f"{w[0]['goodput'] / 1e3:.1f} kb/s，窗口 16 时 {w[4]['goodput'] / 1e3:.1f} kb/s，提高约 {w[4]['goodput'] / w[0]['goodput']:.1f} 倍。"
  f"停等时每段耗时 {w[0]['time'] / 70 * 1000:.0f} ms，"
  "与一个往返的估算一致：数据帧两跳发送 9 ms + 往返传播 40 ms + ACK 两跳发送约 3 ms + 处理时间。窗口超过 16 后吞吐不再增加，"
  f"因为此时瓶颈已变为链路发送时延（70 段 × 4.5 ms ≈ 0.32 s，加上建连和收尾时间，接近实测 {w[4]['time']:.2f} s）。")
FIGURE("f08_transport.png", "传输层性能：(a) 窗口大小与吞吐；(b) 不同噪声下传输 12 KB 的每段平均重传次数")
nz = {(r["noise"], r["coding"]): r for r in TR["noise"]}
P("**噪声与重传**：在 σ = 0.2～1.1 下各传输 12 KB（105 段，窗口 16），所有数据均完整到达。无编码时 σ ≤ 0.6 几乎不重传，"
  f"σ = 0.7 时每段平均重传 {nz[(0.7, False)]['retx'] / 105:.2f} 次，σ = 0.8 时升至 {nz[(0.8, False)]['retx'] / 105:.1f} 次"
  f"（用时 {nz[(0.8, False)]['time']:.1f} s）。这是因为数据帧和 ACK 都要经过两跳，端到端成功率约为单跳成功率的四次方。"
  f"加 Hamming 编码后，σ = 0.8 时仅重传 {nz[(0.8, True)]['retx']} 次、用时 {nz[(0.8, True)]['time']:.2f} s，"
  f"σ = 1.0 时每段平均重传 {nz[(1.0, True)]['retx'] / 105:.2f} 次（图 6b）。"
  "重传以超时为主、NAK 为辅：NAK 只能在后续段到达时才发出，最后几段或 NAK 本身丢失时仍需靠超时恢复。"
  "独立审查中另做了乱序注入（每帧随机延迟 0～30 ms 后才到达），30 KB 数据仍完整到达；6 个客户端同时向一台服务器上传 20 KB 也全部正确、没有死锁。")
P("**流量控制**：接收缓冲设为 8 段，发送窗口 16，接收端应用在第 15～45 条消息期间每读一条暂停 80 ms。"
  "图 7 中，通告窗口 rwnd 在约 0.15 s 时降为 0，发送端随即暂停，在途段数从 8 降到 0～1；"
  "此后每当应用读走一条消息，rwnd 短暂变为 1，发送端立即补发一段，累计确认段数随应用读取速度线性增长；"
  "约 2.6 s 应用恢复快速读取后，rwnd 回到 7～8，剩余数据迅速发完。")
FIGURE("f09_flow.png", "流量控制时序：接收端应用变慢时发送端被 rwnd 节流")

H2("4.2　信道编码：Hamming(7,4)")
P("Hamming(7,4) 码[[8]]把 4 个信息位编码为 7 位码字 [*p*_{1} *p*_{2} *d*_{1} *p*_{3} *d*_{2} *d*_{3} *d*_{4}]，码率 4/7，"
  "最小距离 3，可纠正任意 1 位错误。编码为 **c** = **d**·**G**（mod 2），接收端计算伴随式")
EQ(r"\mathbf{s} = \mathbf{H}\mathbf{r}^{T} \bmod 2,\qquad \mathbf{H} = \left[\begin{matrix}1&0&1&0&1&0&1\\0&1&1&0&0&1&1\\0&0&0&1&1&1&1\end{matrix}\right]")
P("**H** 的第 *j* 列正是 *j* 的二进制表示，因此 **s** 的数值直接给出出错位置（0 表示无错）；单元测试穷举了 16 个信息字 × 7 个错误位置，全部纠正。"
  "PHY 头中的编码标志指示载荷是否编码，编码与否可以逐帧选择。实验在相同的 σ 下比较有无编码（BPSK，*N* = 16）："
  "比特级每点 20 万信息比特，帧级每点 150 个 128 字节帧。")
FIGURE("f10_coding.png", "Hamming(7,4) 性能：(a) 误码率；(b) 纠错率；(c) 帧成功率；(d) 有效速率")
rows8 = []
for r in CO["bit"]:
    if r["raw_err"] == 0:
        continue
    rows8.append([f"{r['noise']}", e(r["ber_uncoded"], 2), e(r["ber_channel"], 2), str(r["raw_err"]), str(r["res_err"]),
                  e(r["ber_decoded"], 2) if r["res_err"] else "0", f"{r['correct_rate'] * 100:.1f}%", e(9 * r["ber_channel"] ** 2)])
TABLE("误码率与纠错率（20 万信息比特 / 35 万编码比特）",
      ["σ", "无编码 BER", "信道 BER *p*", "原始错误", "残余错误", "译码后 BER", "纠错率", "近似 9*p*²"],
      rows8, [1.0, 1.9, 1.9, 1.6, 1.6, 1.9, 1.5, 1.8])
fr = {r["noise"]: r for r in CO["frame"]}
allfix = [r for r in CO["bit"] if r["raw_err"] > 0 and r["res_err"] == 0]
last = CO["bit"][-1]
cross = next((r["noise"] for r in CO["frame"] if r["goodput_coded"] > r["goodput_uncoded"]), None)
P(f"由表 8，信道误码率 *p* ≤ {e(max(r['ber_channel'] for r in allfix))}（σ ≤ {max(r['noise'] for r in allfix)}）时所有错误都被纠正；"
  "随 *p* 增大，一个码字内出现 2 个及以上错误的概率（≈ 21*p*²）上升，"
  f"纠错率降到 σ = {last['noise']} 时的 {last['correct_rate'] * 100:.0f}%。译码后误码率与常用近似 *P*_{{b}} ≈ 9*p*² 同一量级。"
  f"帧级结果更直观：σ = 0.9 时，无编码帧成功率 {fr[0.9]['fsr_uncoded'] * 100:.0f}%、编码后 {fr[0.9]['fsr_coded'] * 100:.0f}%；"
  f"σ = 1.0 时分别为 {fr[1.0]['fsr_uncoded'] * 100:.0f}% 和 {fr[1.0]['fsr_coded'] * 100:.0f}%。"
  f"代价是码率 4/7：低噪声时编码的有效速率只有 {fr[0.4]['goodput_coded'] / 1e3:.1f} kb/s，低于无编码的 {fr[0.4]['goodput_uncoded'] / 1e3:.1f} kb/s；"
  f"σ ≥ {cross} 时编码的有效速率反超（图 8d）。因此信道编码适合在噪声较大时启用，第 4.4 节的链路自适应正是据此自动开关编码。")

H2("4.3　多种调制方式的性能对比")
P("对 AWGN 信道下的相干检测，五种调制的理论误比特率[[9]]为")
EQ(r"P_b^{\mathrm{BPSK}} = P_b^{\mathrm{QPSK}} = Q\left(\sqrt{\frac{2E_b}{N_0}}\right),\quad P_b^{\mathrm{OOK}} = P_b^{\mathrm{BFSK}} = Q\left(\sqrt{\frac{E_b}{N_0}}\right),\quad P_b^{\mathrm{16QAM}} \approx \frac{3}{4}Q\left(\sqrt{\frac{4E_b}{5N_0}}\right)")
P("其中 OOK 的 *E*_{b} 取平均比特能量。仿真时让随机比特经调制后真正通过 `Cable`，按目标 *E*_{b}/*N*_{0} 反算 σ，"
  "每点统计到至少 300 个错误或 30 万比特。图 9(a) 中五种调制的仿真点都落在理论曲线上，说明调制解调实现正确。")
FIGURE("f11_modulation.png", "五种调制的误比特率：(a) 随 *E*_{b}/*N*_{0} 变化；(b) 相同发射幅度下随 σ 变化")
rows9 = []
for m, k, f, need in [("ASK (OOK)", 1, lambda x: Qf(math.sqrt(x)), 9.8), ("BFSK", 1, lambda x: Qf(math.sqrt(x)), 9.8),
                      ("BPSK", 1, lambda x: Qf(math.sqrt(2 * x)), 6.8), ("QPSK", 2, lambda x: Qf(math.sqrt(2 * x)), 6.8),
                      ("16QAM", 4, lambda x: 0.75 * Qf(math.sqrt(0.8 * x)), 10.5)]:
    rows9.append([m, str(k), e(f(10 ** 0.8)), f"{need}", f"{k * 62.5:.1f}"])
TABLE("五种调制的比较（*N* = 16，*f*_{s} = 1 MHz）",
      ["调制", "比特/符号", "理论 BER @ *E*_{b}/*N*_{0} = 8 dB", "BER = 10^{−3} 所需 *E*_{b}/*N*_{0} (dB)", "比特率 (kb/s)"],
      rows9, [2.4, 1.8, 3.6, 3.6, 2.2])
P("比较的口径不同，结论也不同。在相同 *E*_{b}/*N*_{0} 下（图 9a），BPSK 与 QPSK 最好；OOK 与相干 BFSK 的信号点距离小 √2 倍，需要多 3 dB；"
  "16QAM 比 QPSK 多约 3.7 dB，但每符号携带 4 bit，频谱效率是 BPSK 的 4 倍。在相同发射幅度和采样数下（图 9b，对应同一根电缆上的实际选择），"
  "BPSK 最抗噪；QPSK 把功率分到两路，抗噪与 FSK 接近，但速率翻倍；OOK 有一半时间不发能量，抗噪较差；16QAM 速率最高、最先失效。"
  "图 10 为接收端解调前的星座图，可直观看出 16QAM 判决区更小。")
FIGURE("f12_constellation.png", "QPSK 与 16QAM 的接收星座图", width=10.0)

H2("4.4　链路自适应调制编码")
th = AD["threshold"]
P("既然没有一种调制编码在所有噪声下都最优，网络就应该按链路质量实时选择。实现方法是：每个网卡（主机网卡和交换机的每个端口）"
  "用从同一条链路收到的帧的前导码估计 SNR，并做指数平滑（α = 0.3）；由于链路两个方向的噪声参数相同（信道互易），"
  "发送时直接用这个估计从 MCS 表中选出能达到的最高速率（门限再加 1 dB 余量），尚无估计时用最鲁棒的 BPSK + Hamming。"
  "所选方式写入 PHY 头，接收端不需要事先知道。交换机在自适应模式下按每个出端口的链路质量独立重新选择，而不是沿用入帧的方式。")
P("MCS 门限通过实验标定（图 11a）：*N* = 16、141 字节帧，以帧成功率 ≥ 95% 所需的最小每采样 SNR 为门限，得到 "
  + "，".join(f"{k} {v:+.1f} dB" for k, v in th.items()) +
  "。BPSK 不编码与 QPSK + Hamming 门限相同但速率更低，因此不入表；最终 MCS 表为 16QAM、16QAM + Hamming、QPSK、QPSK + Hamming、BPSK + Hamming 五档。")
FIGURE("f17_adaptive.png", "链路自适应：(a) MCS 门限标定；(b) 星型网络中用传输层传 20 KB 的用时（*f*_{s} = 4 MHz，模拟发送时延）")
tr = {(r["noise"], r["scheme"]): r for r in AD["transfer"]}
fmt = lambda r: f"{r['time']:.2f} s" if r["time"] else "失败"
P("图 11(b) 比较了固定 BPSK、固定 BPSK + Hamming、固定 16QAM 与自适应在不同噪声下用传输层传 20 KB 的用时：")
TABLE("固定 MCS 与自适应的传输用时（20 KB，25 s 内未完成记为失败）",
      ["σ", "固定 BPSK", "固定 BPSK+Hamming", "固定 16QAM", "自适应", "自适应主要选择"],
      [[str(n), fmt(tr[(n, "固定 BPSK")]), fmt(tr[(n, "固定 BPSK+H")]), fmt(tr[(n, "固定 16QAM")]), fmt(tr[(n, "自适应")]),
        max(tr[(n, "自适应")]["mcs_used"], key=tr[(n, "自适应")]["mcs_used"].get).replace("+H", " + Hamming")]
       for n in sorted({r["noise"] for r in AD["transfer"]})],
      [1.0, 2.3, 2.8, 2.3, 2.0, 3.2])
a1, b1 = tr[(0.1, "自适应")], tr[(0.1, "固定 BPSK")]
a9, b9 = tr[(0.9, "自适应")], tr[(0.9, "固定 BPSK+H")]
P(f"自适应在所有噪声下都完成了传输：低噪声时选 16QAM，用时 {a1['time']:.2f} s，是固定 BPSK 的 {b1['time'] / a1['time']:.1f} 倍速度；"
  "噪声增大时依次退到 QPSK 和 BPSK + Hamming，而固定 16QAM 在 σ ≥ 0.3 时失败、固定 BPSK 在 σ = 0.9 时失败。"
  f"代价是在门限附近略显保守：σ = 0.9 时自适应用时 {a9['time']:.2f} s，慢于直接固定 BPSK + Hamming 的 {b9['time']:.2f} s，"
  "原因是 1 dB 余量、SNR 估计需要先收到几帧才能收敛，以及偶尔选到略高一档的方式导致重传。")

H2("4.5　应用层：MFTP/1.0 文件传输协议")
P("基于自己的传输层，实现了一个 HTTP 风格的文本协议 MFTP（Mini File Transfer Protocol），用于在主机之间管理和传输文件。"
  "请求由“方法 路径 版本”的请求行、若干头部、空行和正文组成，响应由状态行、头部和正文组成：")
CODE("PUT /report.txt MFTP/1.0                 MFTP/1.0 201 Created\n"
     "User-Agent: mftp-cli                     Server: mftpd\n"
     "Connection: keep-alive                   Location: /report.txt\n"
     "Content-Length: 1980                     Content-Length: 0\n"
     "Content-SHA256: dd39db13...\n"
     "\n"
     "<文件内容>")
TABLE("MFTP 方法与状态码",
      ["方法", "语义", "成功响应", "错误响应"],
      [["LIST /", "列出文件名、大小、SHA-256 前 8 位", "200", "—"],
       ["GET /name", "下载文件", "200", "404 文件不存在，400 非法路径"],
       ["HEAD /name", "仅取文件大小与哈希", "200", "404"],
       ["PUT /name", "上传（新建或覆盖）", "201 / 200", "413 超过 256 KB，400 非法路径"],
       ["DELETE /name", "删除文件", "204", "404"],
       ["ECHO /", "回显正文（连通性测试）", "200", "—"],
       ["其他方法", "—", "—", "405 Method Not Allowed"]],
      [2.6, 4.8, 2.2, 4.0], align="llll")
P("实现要点：（1）每个请求和响应各作为一条传输层消息发送（EOM 标志保留消息边界），一个连接上可串行处理多个请求（keep-alive）；"
  "（2）接收方用 Content-Length 和 Content-SHA256 做端到端完整性校验，任一不符即判为协议错误；"
  "（3）服务器读写真实磁盘目录，拒绝含“/”“..”或以“.”开头的文件名，防止路径穿越；（4）服务器为每个连接创建一个线程。"
  "在 σ = 0.5 的星型网络中，H1 作为客户端访问 H4 上的服务器，依次执行的请求与结果见表 12（由 `exp_functional.py` 生成）；"
  "独立审查中还验证了 200 KB 文件的上传和下载、超过 256 KB 返回 413、畸形请求和错误版本号返回 400。"
  "另提供交互式客户端 `demos/mftp_shell.py`，可在现场执行 ls / get / put / rm 等命令。")
TABLE("MFTP 请求序列（σ = 0.5）", ["请求", "响应", "响应正文长度"],
      [[r["request"], f"{r['code']} {r['reason']}", f"{r['body_len']} B"] for r in FN["mftp"]], [5.0, 4.6, 4.0], align="lll")

H2("4.6　并发处理")
P("系统中各处都使用多线程：交换机每个端口一个接收线程和一个发送线程；主机有接收线程；传输层每台主机有独立的发送线程和 10 ms 周期的定时器线程，"
  "使回 ACK 不阻塞收包；MFTP 服务器每个连接一个线程；多交换机时每台交换机还有一个生成树 hello 线程。"
  "共享状态（转发表、连接表、窗口、端口角色）用锁和条件变量保护，每根 `Cable` 同一时刻只有一个发送者。"
  "实验中令线路按 *f*_{s} = 4 MHz 模拟发送时延，使设备“忙”有实际时长。")
FIGURE("f14_concurrency.png", "并发性能：(a) 多台主机同时发送；(b) 多个客户端同时下载")
s1_, s6, q6 = CC["server"][0], CC["server"][3], CC["server_serial"][3]
P("**交换机**：*n* 台主机同时各向同一台主机发 20 条消息（不重传，负载不超过出口容量）。多线程交换机在 *n* = 1～6 时交付率均为 100%；"
  "单访问交换机在 *n* = 2、3、4、6 时交付率恰为 50%、33%、25%、17%，即 1/*n*，因为它转发一帧期间其他 *n* − 1 个端口同时到达的帧都被丢弃（图 12a）。"
  "负载超过出口容量时的情况见第 3.4 节。"
  f"**服务器**：每条链路 30 ms 传播时延，客户端窗口 4，*n* 个客户端同时 GET 一个 6 KB 文件。单客户端用时 {s1_:.2f} s；"
  f"6 个客户端时，每连接一线程的服务器用时 {s6:.2f} s，串行服务器用时 {q6:.2f} s，加速 {q6 / s6:.2f} 倍（图 12b），所有下载内容均正确。"
  "加速比小于 6 是因为所有响应都要经过服务器所在的同一条链路：6 个文件约 320 段，仅该链路的发送时延就约 1.4 s，"
  "并发只能消除各连接等待往返时延的空闲，不能突破瓶颈链路的速率。")

H2("4.7　无线通信：瑞利衰落、分集与 MIMO")
H3("（1）接入网络协议栈的无线链路")
P("`FadingCable` 继承课程的 `Cable`，每传一个突发先乘一个独立的瑞利块衰落增益 *h* 再经过 `Cable` 的衰减和噪声；"
  "`DiversityCable` 由 *N*_{r} 根相互独立的 `FadingCable` 组成，返回 *N*_{r} 路接收信号。接收端 PHY 在前导码上分别估计各支路增益 *ĝ*_{i}，"
  "按最大比合并（MRC）得到 *r* = Σ*ĝ*_{i}*r*_{i} 后再走原来的单支路解调流程，因此主机、交换机、传输层代码都无需修改。"
  "由于本系统的通带收发机只做同相相干检测，衰落采用实数等效模型：|*h*| 服从瑞利分布（E[*h*²] = 1），相位只取 0 或 π，"
  "这是对任意载波相位的简化。")
FIGURE("f16_wireless_net.png", "无线链路接入网络后的帧交付率（经完整 PHY/MAC，每点 150 帧）", width=8.5)
dl = WN["delivery"]
i5 = WN["noises"].index(0.5)
wt = WN["transport"]
P(f"图 13 中，同为 σ = 0.5 时 AWGN 信道交付 {dl['AWGN Cable'][i5] * 100:.0f}%，瑞利衰落单支路只有 {dl['Rayleigh 1 rx'][i5] * 100:.0f}%"
  "（深衰落的突发整帧丢失），2 支路 MRC 提升到 "
  f"{dl['Rayleigh 2 rx MRC'][i5] * 100:.0f}%，4 支路 MRC 达到 {dl['Rayleigh 4 rx MRC'][i5] * 100:.0f}%，甚至在 σ = 0.7 时超过无衰落的 AWGN "
  f"（{dl['Rayleigh 4 rx MRC'][-1] * 100:.0f}% 对 {dl['AWGN Cable'][-1] * 100:.0f}%），这是 4 根天线的阵列增益。"
  f"用传输层在 σ = 0.4 的衰落链路上传 20 KB：单支路重传 {wt['Rayleigh 1 rx']['retx']} 次、用时 {wt['Rayleigh 1 rx']['time']:.2f} s，"
  f"2 支路重传 {wt['Rayleigh 2 rx MRC']['retx']} 次、用时 {wt['Rayleigh 2 rx MRC']['time']:.2f} s，"
  f"4 支路重传 {wt['Rayleigh 4 rx MRC']['retx']} 次，数据均完整到达。")
H3("（2）多天线技术的符号级分析")
P("为比较发端波束成形和空间复用，另做复基带符号级仿真（不经过网络）。*N*_{t} 发 *N*_{r} 收的块衰落信道为")
EQ(r"\mathbf{y} = \mathbf{H}\mathbf{x} + \mathbf{n},\qquad H_{ij} \sim \mathcal{CN}(0,1),\quad \mathbf{n} \sim \mathcal{CN}(\mathbf{0}, N_0\mathbf{I})")
P("每块 64 个 BPSK 符号内 **H** 不变，接收端已知 **H**，总发射功率归一化为 1，每点 6 000 个衰落块。比较的方案有：SISO；1×2、1×4 最大比合并（MRC，"
  "合并权 **h**^{H}/‖**h**‖）；2×1 发端最大比传输（MRT，预编码 **h**^{H}/‖**h**‖）；2×2 特征波束成形（对 **H** 做 SVD，"
  "发端用 **v**_{1} 预编码、收端用 **u**_{1} 合并，等效增益为最大奇异值 σ_{1}）；以及 2×2 空间复用加迫零检测（两路独立数据流，速率翻倍）。"
  "遍历容量按[[10]]计算：")
EQ(r"C = \mathbb{E}\left[\log_2\det\left(\mathbf{I}_{N_r} + \frac{\mathrm{SNR}}{N_t}\mathbf{H}\mathbf{H}^{H}\right)\right]")
FIGURE("f15_wireless.png", "多天线技术：(a) 瑞利衰落下各方案的误比特率；(b) MIMO 遍历容量")
sys.path.insert(0, ROOT)
from netsim.wireless import ber_scheme, ergodic_capacity  # noqa: E402
B10 = {k: ber_scheme(k, 10, n_blocks=6000) for k in ("siso", "mrc2", "mrt2", "mrc4", "eig2x2", "smux2x2_zf")}
c44, c11, c12 = (ergodic_capacity(4, 4, 30, trials=600), ergodic_capacity(1, 1, 30, trials=600), ergodic_capacity(1, 2, 30, trials=600))
P(f"由图 14(a)，在 10 dB 时 SISO 瑞利信道误码率为 {e(B10['siso'])}，远高于 AWGN，且曲线每 10 dB 只下降约一个数量级（分集阶数 1）。"
  f"1×2 MRC 降到 {e(B10['mrc2'])}，1×4 MRC 降到 {e(B10['mrc4'])}，斜率分别对应分集阶数 2 和 4。"
  f"2×1 MRT 与 1×2 MRC 在理论上等价（等效增益都是 ‖**h**‖²），仿真值 {e(B10['mrt2'])} 与 {e(B10['mrc2'])} 一致。"
  f"2×2 特征波束成形同时利用发端和收端天线，分集阶数为 4，误码率 {e(B10['eig2x2'])}，与 1×4 MRC 接近。2×2 空间复用加 ZF 每路只有一半功率、"
  f"分集阶数为 *N*_{{r}} − *N*_{{t}} + 1 = 1，误码率 {e(B10['smux2x2_zf'])}，反而高于 SISO，但速率翻倍。容量方面（图 14b），30 dB 时 4×4 为 {c44:.1f} bit/s/Hz，"
  f"约为 1×1（{c11:.1f} bit/s/Hz）的 {c44 / c11:.1f} 倍，接近 min(*N*_{{t}}, *N*_{{r}}) = 4 倍的复用增益；1×2 只比 1×1 多约 {c12 - c11:.1f} bit/s/Hz（阵列增益）。")

# ============================================================ 5 测试与复现
H1("5　测试与复现")
P("`tests/run_tests.py` 包含 22 个单元与集成测试，全部通过：CRC-32 与 zlib 一致、CRC-8 标准校验值、Hamming 纠正每个码字的单比特错误、"
  "字符串与比特互转、任意长度比特流的精确恢复、5 种调制 × 有无编码的 PHY 收发、纯噪声不被误判为帧、帧前 5 000 采样偏移与载荷含前导码图案时的同步、"
  "CRC 检出篡改、乱序分片重组、跨消息拼接被整条消息 CRC 拦截、点对点长消息、星型网络的单播与过滤、本机回环与非法地址、两级交换、"
  "成环拓扑下生成树阻止广播风暴、15% 丢帧下的可靠传输、RST 与临时端口耗尽、零窗口探测不计入重传、链路自适应的 MCS 选择、"
  "无线多支路分集、MFTP 的上传/下载/404/路径穿越/删除，以及应用层消息的完整性校验。复现方法（在项目根目录）：")
CODE("pip install -r requirements.txt     # 协议栈、演示、实验只需 numpy + matplotlib\n"
     "python tests/run_tests.py          # 22 个测试\n"
     "python demos/demo_level1.py        # Level 1 演示（--step 逐步执行，--seed N 固定种子）\n"
     "python demos/demo_level2.py        # Level 2 演示（含生成树）\n"
     "python demos/demo_level3.py all    # transport / coding / modulation / app / concurrency / adaptive / wireless\n"
     "python demos/mftp_shell.py         # 交互式 MFTP 客户端\n"
     "python experiments/run_all.py      # 重新运行全部实验，结果写入 results/（约 4.5 分钟）\n"
     "pip install -r requirements-report.txt && python report/make_figures.py && python report/build_report.py")
P("随机性说明：`Cable` 使用 NumPy 全局随机数。单线程实验和演示（误码率、编码、香农、Level 1 噪声表等）在固定种子下可逐位复现；"
  "多线程网络实验中各线程抽取随机数的先后次序取决于调度，重复运行时数值会有统计范围内的小幅波动"
  "（例如独立复跑时窗口 16 的吞吐在 121.5～124.7 kb/s 之间），趋势和结论不变。")

# ============================================================ 6 总结
H1("6　总结")
P("本项目实现了从物理层到应用层的完整通信系统，并对各层做了定量验证：Level 1 中五种调制的误码率与理论吻合，所有出错的帧都被 CRC-32 检出，"
  f"离线遍历得到的最优有效速率随 SNR 的变化与香农容量趋势一致，达到容量的 {min(effs) * 100:.0f}%～{max(effs) * 100:.0f}%，差距来自符号率上限、帧开销和编码增益不足；"
  "Level 2 的自学习交换机能正确寻址和转发，支持多主机同时发送、多跳转发，并用生成树防止环路；"
  f"Level 3 的选择重传协议在噪声、丢帧和乱序下保证数据完整，滑动窗口使吞吐提高约 {w[4]['goodput'] / w[0]['goodput']:.0f} 倍，流量控制能按接收端读取速度节流；"
  "Hamming(7,4) 在高噪声下同时提高了交付率和有效速率；链路自适应调制编码在各种噪声下都能完成传输；"
  f"MFTP 协议实现了完整的请求-响应文件管理；多线程设计使交换机在多主机并发时不丢帧，服务器并发服务提速 {q6 / s6:.2f} 倍；"
  "瑞利衰落信道接入网络后，多支路 MRC 显著提高了交付率，符号级仿真展示了分集、波束成形和空间复用之间的取舍。"
  "主要的局限是：传输层没有拥塞控制，多条流超额订阅同一出口时只能依靠窗口和重传；无线链路采用实数等效衰落模型，未估计任意载波相位，"
  "发端波束成形和空间复用只在符号级仿真中实现；Hamming(7,4) 纠错能力有限，可换用卷积码或 LDPC 码进一步逼近容量。")

# ============================================================ References
p = cell.add_paragraph(); pfmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 10, 4, 1.2)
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
    r = p.add_run(f"[{i}]\t{ref}"); set_font(r, 9)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(0.8))

# ============================================================ Experience
exp = tbl.cell(2, 0)
eps = exp.paragraphs
for p in eps[1:]:
    p._element.getparent().remove(p._element)
cell = exp
P("开发过程中遇到的主要问题与解决方法如下（均为本项目实际出现并在代码中修正的问题）：", first=0)
ITEM("1.", "**帧何时开始、幅度多大。** 这是设计物理层时首先要解决的问题：帧在随机空闲后到达，且被 `Cable` 衰减，OOK/16QAM 的固定判决门限会偏离。"
     "解决：用 Barker 前导码互相关定位帧起点，同时用最小二乘估计增益和 SNR，判决前先做幅度归一化。后来把同步改为在整段信号上搜索时，"
     "曾因载波使相邻采样的相关值也接近峰值而偏移 1 个采样，导致 ASK/FSK/16QAM 全部失败；改为“最早强峰附近取局部最大值”后恢复。")
ITEM("2.", "**大于接收缓冲的单条消息导致死锁。** 最初把正在拼装的消息片段计入接收窗口，一条 20 KB 的消息超过 16 段的缓冲后 rwnd 降为 0，"
     "而消息又必须收齐才能交付，发送端无限重传同一段。解决：拼装缓冲视为已交给应用，rwnd 只统计乱序段和已完成但未读的消息。")
ITEM("3.", "**高噪声下吞吐崩溃。** 最初对 RTO 做全局指数退避，σ = 0.8 时 RTO 很快涨到上限 3 s，60 s 内只确认了 32 段；"
     "NAK 也因时间条件过严几乎不触发。噪声丢包是随机的而不是拥塞，退避只会浪费时间。解决：每段独立计时、退避上限 ×4、RTO 上限 1 s，"
     "NAK 以“距上次发送超过一个 SRTT”为条件；修改后同样条件下 20 KB 在约 34 s 内完成。配合 Hamming 编码从源头降低误帧率后，重传几乎消失。")
ITEM("4.", "**多线程下的阻塞与竞争。** 设计并发结构时需要避免两类问题：在接收线程里直接回 ACK 会让收包等待发送完成；"
     "多个线程同时调用同一根 `Cable` 的 transmit 会打乱其内部保存的调试信号。做法：每根线一把锁；传输层设独立的发送队列和线程；窗口等待用条件变量；交换机转发表加锁；交换机输出队列满时丢帧，由传输层恢复。")
ITEM("5.", "**独立审查发现的隐藏缺陷。** 完成后以助教视角做了一次对抗式审查（剪断电缆、边界长度、乱序注入、端口耗尽、成环拓扑等），发现并修复了："
     "MSGID 回绕加丢片时两条消息的分片会被静默拼接（加整条消息 CRC、MSGID 扩为 16 位）；临时端口耗尽时 connect 死循环（有界遍历后报错）；"
     "零窗口探测段被接收端丢弃后靠超时重发、污染重传统计（改为不带数据的 PROBE）；连接未监听端口要等 10 s（加 RST）；"
     "成环时广播风暴（加生成树）；比特流只能精确到字节、帧同步只能容忍约 64 个采样的偏移（PHY 头记录补位数、FFT 全段同步）；"
     "以及连接关闭后仍阻塞在 send 中的线程要等 60 s 才退出（close 时唤醒）。审查还指出原报告“同时发送交付 100%”没有交代负载条件，"
     "已补充超额订阅实验（第 3.4 节）。")
doc.save(OUT)
print("saved", OUT)
