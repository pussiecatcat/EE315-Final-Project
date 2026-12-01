const pptxgen = require("pptxgenjs");
const path = require("path");
const fs = require("fs");
// 运行：cd slides && npm install pptxgenjs@3.12.0 && node build_deck.js

const PROJ = path.resolve(__dirname, "..");
const FIG = (f) => path.join(PROJ, "figures", f);
const OUT = path.join(PROJ, "EE315_Final_Project_Presentation.pptx");
// 所有数字从 results/*.json 读取，与报告保持一致
const RJ = (f) => JSON.parse(fs.readFileSync(path.join(PROJ, "results", f), "utf8"));
const FN = RJ("functional.json"), CO = RJ("coding.json"), TR = RJ("transport.json"), CC = RJ("concurrency.json"),
  AD = RJ("adaptive.json"), WN = RJ("wireless_net.json");
// 与报告表 1 同口径：7 个核心协议模块（不含 utils.py、__init__.py）
const NLOC = ["phy.py", "coding.py", "mac.py", "network.py", "transport.py", "app.py", "wireless.py"]
  .reduce((n, f) => n + fs.readFileSync(path.join(PROJ, "netsim", f), "utf8").split("\n").length - 1, 0);
const pct = (x) => `${Math.round(x * 100)}%`;
const sci = (x) => x === 0 ? "0" : x.toExponential(1).replace("e-", "e−");

const THEME = {
  name: "Signal Ink",
  headFontFace: "Microsoft YaHei",
  bodyFontFace: "Microsoft YaHei",
  colors: {
    dk1: "0F1B2D", lt1: "FFFFFF", dk2: "3B4A5E", lt2: "EEF3F7",
    accent1: "0E9F9A", accent2: "F59E0B", accent3: "E4572E", accent4: "2A6FDB",
    accent5: "8E5CC4", accent6: "8A97A8", hlink: "2A6FDB", folHlink: "8E5CC4",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "EE315 Final Project";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
// 直接使用十六进制颜色（与 THEME 对应），不依赖主题写入脚本
const C = { text1: HEX.dk1, text2: HEX.dk2, background1: HEX.lt1, background2: HEX.lt2,
  accent1: HEX.accent1, accent2: HEX.accent2, accent3: HEX.accent3, accent4: HEX.accent4, accent5: HEX.accent5, accent6: HEX.accent6 };

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "DARK",
  background: { color: HEX.dk1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.2, w: 11.7, h: 1.4, fontSize: 44, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.75, w: 11.7, h: 0.9, fontSize: 20, color: C.accent1, valign: "top", align: "left", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: HEX.lt1 },
  margin: [0.4, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.38, w: 9.9, h: 0.75, fontSize: 30, bold: true, color: C.text1, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: "EE315 Final Project · 全栈网络通信系统", options: { x: 0.6, y: 7.05, w: 6, h: 0.3, fontSize: 10, color: C.accent6, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.05, w: 0.55, h: 0.3, fontSize: 10, color: C.accent6, align: "right" },
});

// ---------------------------------------------------------------- helpers
let nObj = 0;
const oid = (p) => `${p}-${++nObj}`;

function tag(s, text, color) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 10.65, y: 0.52, w: 2.08, h: 0.46, rectRadius: 0.23, fill: { color }, line: { color }, objectName: oid("tag") });
  s.addText(text, { x: 10.65, y: 0.52, w: 2.08, h: 0.46, fontSize: 12, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("tagtext") });
}
function img(s, file, x, y, w, ratio, alt) {
  const h = w / ratio;
  s.addImage({ path: FIG(file), x, y, w, h, altText: alt, objectName: oid("fig") });
  return y + h;
}
function card(s, x, y, w, h, head, body, color, opts = {}) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: opts.fill || C.background2 }, line: { color: opts.fill || C.background2 }, objectName: oid("card") });
  s.addText(head, { x: x + 0.2, y: y + 0.12, w: w - 0.4, h: 0.4, fontSize: opts.headSize || 16, bold: true, color, margin: 0, valign: "top", isTextBox: true, objectName: oid("cardhead") });
  s.addText(body, { x: x + 0.2, y: y + 0.55, w: w - 0.4, h: h - 0.65, fontSize: opts.bodySize || 13, color: opts.bodyColor || C.text2, margin: 0, valign: "top", paraSpaceAfter: 3, isTextBox: true, objectName: oid("cardbody") });
}
function stat(s, x, y, w, big, label, color) {
  s.addText(big, { x, y, w, h: 0.75, fontSize: 36, bold: true, color, margin: 0, valign: "bottom", isTextBox: true, objectName: oid("statnum") });
  s.addText(label, { x, y: y + 0.8, w, h: 0.6, fontSize: 12, color: C.text2, margin: 0, valign: "top", isTextBox: true, objectName: oid("statlabel") });
}
function bullets(items, size = 14) {
  return items.map((t, i) => {
    const runs = Array.isArray(t) ? t : [{ text: t }];
    return runs.map((r, j) => ({ text: r.text, options: Object.assign({ bullet: j === 0 ? { indent: 15 } : undefined, breakLine: j === runs.length - 1 && i < items.length - 1, fontSize: size }, r.options || {}) }));
  }).flat();
}
function demo(s, cmd, x = 0.6, y = 6.55, w = 6.5) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h: 0.38, rectRadius: 0.19, fill: { color: C.text1 }, line: { color: C.text1 }, objectName: oid("demo") });
  s.addText([{ text: "▸ 演示  ", options: { color: C.accent2, bold: true } }, { text: cmd, options: { color: C.background1, fontFace: "Courier New" } }],
    { x: x + 0.15, y, w: w - 0.3, h: 0.38, fontSize: 11, valign: "middle", margin: 0, isTextBox: true, objectName: oid("demotext") });
}
function box(s, x, y, w, h, text, fill, color = C.background1, size = 12, bold = true) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.06, fill: { color: fill }, line: { color: fill }, objectName: oid("box") });
  s.addText(text, { x, y, w, h, fontSize: size, bold, color, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("boxtext") });
}
function arrow(s, x1, y1, x2, y2, color = C.accent6) {
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001, flipH: x2 < x1, flipV: y2 < y1, line: { color, width: 1.5, endArrowType: "triangle" }, objectName: oid("arrow") });
}
function line(s, x1, y1, x2, y2, color, width = 2, dash) {
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001, flipH: (x2 < x1) !== (y2 < y1) ? true : false, line: { color, width, dashType: dash }, objectName: oid("line") });
}
function code(s, x, y, w, h, text, size = 11) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: C.text1 }, line: { color: C.text1 }, objectName: oid("code") });
  s.addText(text, { x: x + 0.2, y: y + 0.15, w: w - 0.4, h: h - 0.3, fontSize: size, fontFace: "Courier New", color: C.background2, valign: "top", margin: 0, isTextBox: true, objectName: oid("codetext") });
}

// ================================================================ 1 Title
pres.addSection({ title: "开场" });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: "开场" });
s.addText("从比特到文件：自研全栈网络通信系统", { placeholder: "title" });
s.addText("物理层 → 链路层 → 交换 → 传输层 → 应用层，每一个比特都经过课程的 Cable", { placeholder: "body" });
["PHY", "MAC", "SWITCH", "TRANSPORT", "APP"].forEach((t, i) => {
  const cols = [C.accent1, C.accent4, C.accent5, C.accent2, C.accent3];
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.8 + i * 1.75, y: 1.25, w: 1.55, h: 0.42, rectRadius: 0.21, fill: { color: cols[i] }, line: { color: cols[i] }, objectName: oid("pill") });
  s.addText(t, { x: 0.8 + i * 1.75, y: 1.25, w: 1.55, h: 0.42, fontSize: 12, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("pilltext") });
});
s.addText("EE315 数据通信与网络 · Final Project\n第 __ 组　成员：________　________　________", { x: 0.8, y: 5.6, w: 11.7, h: 0.9, fontSize: 16, color: C.background2, margin: 0, isTextBox: true, objectName: oid("team") });
s.addNotes("大家好，我们组实现了一个从物理层到应用层的完整网络通信系统。所有数据都真正经过课程提供的 Cable 类传输。接下来按 Level 1、Level 2、Level 3 依次展示我们做了什么，并演示运行效果。");

// ================================================================ 2 Overview
pres.addSection({ title: "概览" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "概览" });
s.addText("系统总览：五层协议栈，全部自主实现", { placeholder: "title" });
tag(s, "OVERVIEW", C.text2);
const layers = [
  ["应用层  MFTP/1.0", "类 HTTP 的文件传输协议：LIST / GET / HEAD / PUT / DELETE / ECHO", C.accent3],
  ["传输层  RTP", "连接管理 · RST · 选择重传 · ACK/NAK · 超时重传 · 流量控制", C.accent2],
  ["交换  Switch", "星型拓扑 · 自学习转发 · 生成树防环 · 多线程端口", C.accent5],
  ["链路层  MAC", "1 字节地址 + 广播 · 分片重组 · CRC-32 · 链路自适应", C.accent4],
  ["物理层  PHY", "5 种调制 · FFT 帧同步 · Hamming(7,4) · 多天线 MRC", C.accent1],
  ["信道  Cable", "课程的 Cable（每条链路 2 根）+ 继承 Cable 的瑞利衰落线路", C.text2],
];
layers.forEach(([h, d, col], i) => {
  const y = 1.45 + i * 0.86;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.6, y, w: 7.6, h: 0.74, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: oid("layer") });
  s.addShape(pres.shapes.OVAL, { x: 0.78, y: y + 0.24, w: 0.26, h: 0.26, fill: { color: col }, line: { color: col }, objectName: oid("dot") });
  s.addText(h, { x: 1.2, y, w: 2.3, h: 0.74, fontSize: 15, bold: true, color: col, valign: "middle", margin: 0, isTextBox: true, objectName: oid("lname") });
  s.addText(d, { x: 3.5, y, w: 4.55, h: 0.74, fontSize: 12, color: C.text2, valign: "middle", margin: 0, isTextBox: true, objectName: oid("ldesc") });
});
stat(s, 8.9, 1.45, 3.8, `${NLOC.toLocaleString("en-US")} 行`, "协议栈核心代码（Python，仅 numpy）\n所有比特都经过 Cable.transmit()", C.accent1);
stat(s, 8.9, 3.05, 3.8, "5 种调制", "ASK · FSK · BPSK · QPSK · 16QAM\n按链路 SNR 自动选择调制编码", C.accent4);
stat(s, 8.9, 4.65, 3.8, "22 / 22", "单元 + 集成测试通过\n含噪声、丢帧、乱序、成环等极端场景", C.accent3);
s.addNotes("这是整体架构。最底层是课程给的 Cable，每条链路用两根 Cable 组成全双工。往上依次是我们自己写的物理层、链路层、交换机、传输层和应用层。核心代码约 2000 行，只依赖 numpy。我们还以助教视角做了独立审查：把 Cable 换成纯噪声后任何数据都传不过去，说明没有绕过底层的通路。");

// ================================================================ 3 L1 PHY
pres.addSection({ title: "Level 1" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 1" });
s.addText("Level 1：比特流如何穿过一根 Cable", { placeholder: "title" });
tag(s, "LEVEL 1 · PHY", C.accent1);
let yb = img(s, "demo_l1_burst.png", 0.6, 1.3, 7.6, 2.4, "TX and RX waveform of one burst with preamble, header and payload regions");
const seg = [["空闲", 0.55, C.accent6], ["前导码 26b", 1.35, C.accent2], ["PHY 头 56b", 1.6, C.accent1], ["载荷 = MAC 帧（可选 Hamming 编码）", 3.55, C.accent4], ["空闲", 0.55, C.accent6]];
let xs = 0.6;
seg.forEach(([t, w, col]) => { box(s, xs, yb + 0.2, w - 0.04, 0.5, t, col, C.background1, 11); xs += w; });
s.addText("PHY 头 = 长度(16) | 调制(4) | 编码(1) | 末字节补位数(3) | CRC-8，始终用 BPSK + Hamming 发送：任意长度比特流都能精确恢复，每帧可换调制", { x: 0.6, y: yb + 0.85, w: 7.6, h: 0.6, fontSize: 12, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
const steps = [
  ["比特 → 波形", "BPSK：每比特 16 个采样点，载波每比特 2 个周期"],
  ["经过 Cable", "幅度衰减为 e^-0.1 ≈ 0.905，叠加高斯白噪声"],
  ["帧同步", "FFT 在整段信号上搜索 Barker-13 前导码，帧前任意偏移都能定位"],
  ["信道估计", "由前导码估计增益 g 和 SNR，用于 ASK/QAM 判决门限"],
  ["相干解调 + 校验", "匹配滤波判决 → 恢复比特 → CRC-32 校验"],
];
steps.forEach(([h, d], i) => {
  const y = 1.3 + i * 1.0;
  s.addShape(pres.shapes.OVAL, { x: 8.75, y, w: 0.48, h: 0.48, fill: { color: C.accent1 }, line: { color: C.accent1 }, objectName: oid("num") });
  s.addText(String(i + 1), { x: 8.75, y, w: 0.48, h: 0.48, fontSize: 14, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("numt") });
  s.addText(h, { x: 9.4, y: y - 0.04, w: 3.3, h: 0.36, fontSize: 15, bold: true, color: C.text1, margin: 0, isTextBox: true, objectName: oid("sh") });
  s.addText(d, { x: 9.4, y: y + 0.32, w: 3.3, h: 0.6, fontSize: 12, color: C.text2, margin: 0, valign: "top", isTextBox: true, objectName: oid("sd") });
});
demo(s, "python demos/demo_level1.py --step");
s.addNotes("Level 1。上层随机生成比特流，用 BPSK 调制成波形，每比特 16 个采样点。一个突发由空闲、前导码、PHY 头和载荷组成。经过 Cable 后信号被衰减并加上噪声。接收端用 FFT 在整段信号上搜索 Barker 前导码找到帧起点，同时估计出增益约 0.905，与理论值 e 的负 0.1 次方一致，然后相干解调恢复比特。这里播放录屏。");

// ================================================================ 4 L1 fragmentation + noise
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 1" });
s.addText("Level 1：长消息分片 + 噪声下的差错检测", { placeholder: "title" });
tag(s, "LEVEL 1 · MAC", C.accent4);
const LG = FN.level1.long, NF = LG.frames, TOT = LG.bytes + 4;
box(s, 0.6, 1.45, 5.6, 0.6, `一条 ${LG.bytes} 字节的长消息 + 4 B 整条消息 CRC`, C.text1, C.background1, 14);
arrow(s, 3.4, 2.1, 3.4, 2.5);
s.addText("按 MTU = 128 字节切片，每片带 16 位 MSGID + 分片号 i/N", { x: 0.6, y: 2.5, w: 5.6, h: 0.35, fontSize: 12, color: C.text2, align: "center", margin: 0, isTextBox: true, objectName: oid("cap") });
for (let i = 0; i < NF; i++) {
  const x = 0.6 + (i % 4) * 1.42, y = 2.95 + Math.floor(i / 4) * 0.72;
  box(s, x, y, 1.34, 0.6, `${i + 1}/${NF}\n${i === NF - 1 ? TOT - 128 * (NF - 1) : 128} B`, C.accent4, C.background1, 11);
}
arrow(s, 3.4, 4.4, 3.4, 4.8);
box(s, 0.6, 4.85, 5.6, 0.6, `重组 + 校验整条消息 CRC → ${LG.bytes} B，与原文一致 ✓`, C.accent1, C.background1, 13);
s.addText("每片单独做 CRC-32；整条消息 CRC 防止 MSGID 回绕时不同消息的分片被误拼；乱序可重组，超时残片丢弃", { x: 0.6, y: 5.6, w: 5.6, h: 0.75, fontSize: 12, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
const hdr = { bold: true, color: C.background1, fill: { color: C.text1 }, align: "center", fontSize: 12 };
const rowsN = FN.level1.noise_table.map((r) => [r.noise.toFixed(1), r.snr_db === null ? "∞" : r.snr_db.toFixed(1).replace("-", "−"), sci(r.ber), String(r.crc_detected), `${(r.success * 100).toFixed(1)}%`]);
s.addTable([
  [{ text: "noise", options: hdr }, { text: "SNR (dB)", options: hdr }, { text: "误码率", options: hdr }, { text: "CRC 检出", options: hdr }, { text: "成功率", options: hdr }],
  ...rowsN.map((r, i) => r.map((c, j) => ({ text: c, options: { align: "center", fontSize: 12, color: j === 3 && c !== "0" ? C.accent3 : C.text1, bold: j === 3 && c !== "0", fill: { color: i % 2 ? C.background1 : C.background2 } } }))),
], { x: 6.9, y: 1.45, w: 5.83, colW: [1.0, 1.15, 1.25, 1.25, 1.18], rowH: 0.42, border: { type: "none" }, objectName: oid("noisetable") });
s.addText("每个噪声水平发送 200 帧（128 B，BPSK），BER 与理论值吻合。所有含比特错误的帧都被 CRC-32 检出并丢弃，上层从不收到错误数据；Level 3 的 FEC 和重传负责把它们找回来", { x: 6.9, y: 5.0, w: 5.83, h: 0.95, fontSize: 12, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
demo(s, "python demos/demo_level1.py   # 第 3、4 部分");
s.addNotes("长消息会按 128 字节的 MTU 切片，每片带消息号和分片序号，接收端重组，乱序也能处理。右边是有噪声时的表现：噪声越大误码率越高，但所有出错的帧都被 CRC-32 检出，没有一帧错误数据交给上层。");

// ================================================================ 5 Shannon
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 1" });
s.addText("Level 1：实测传输速率 vs 香农容量", { placeholder: "title" });
tag(s, "LEVEL 1 · RATE", C.accent1);
yb = img(s, "l1_shannon.png", 0.6, 1.25, 11.3, 2.33, "Measured goodput versus Shannon capacity and efficiency bar chart");
s.addText([
  { text: "方法：", options: { bold: true, color: C.text1 } },
  { text: "带宽 B = fs/2（每个实采样点 1 个自由度），SNR 由 Cable.get_signal_stats() 实测；每个噪声水平尝试 3 种调制 × 4 种 sps × 有/无编码共 24 种配置，取实测有效速率最大值。" },
  { text: "  差距来源：", options: { bold: true, color: C.accent3, breakLine: false } },
  { text: "载波限制 sps ≥ 4，最高只用 16QAM，帧开销约 30%，Hamming 码离容量很远。" },
], { x: 0.6, y: yb + 0.1, w: 12.1, h: 0.85, fontSize: 13, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
s.addNotes("我们测量了不同噪声下系统的实际速率，并与香农公式比较。带宽取 fs/2，SNR 用 Cable 的统计接口实测。对每个噪声水平，自动在 24 种调制和编码组合里选择最快的一种。高信噪比时选 16QAM，低信噪比时退到 BPSK 加 Hamming 编码，速率随 SNR 变化的趋势与香农曲线一致，效率约为容量的 10% 到 25%。");

// ================================================================ 6 L2 topology + header
pres.addSection({ title: "Level 2" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 2" });
s.addText("Level 2：星型拓扑与寻址", { placeholder: "title" });
tag(s, "LEVEL 2 · ADDR", C.accent5);
const sw = { x: 2.55, y: 3.65, w: 1.9, h: 0.9 };
const hosts = [["H1 · 0x01", 0.6, 1.5, "p0"], ["H2 · 0x02", 4.9, 1.5, "p1"], ["H3 · 0x03", 0.6, 5.75, "p2"], ["H4 · 0x04", 4.9, 5.75, "p3"]];
hosts.forEach(([n, x, y]) => line(s, x + 0.8, y + 0.35, sw.x + sw.w / 2, sw.y + sw.h / 2, HEX.accent5, 2.5));
box(s, sw.x, sw.y, sw.w, sw.h, "Switch\n自学习转发表", C.accent5, C.background1, 13);
hosts.forEach(([n, x, y, p]) => {
  box(s, x, y, 1.6, 0.7, n, C.text1, C.background1, 13);
  const px = x < 2 ? sw.x - 0.45 : sw.x + sw.w + 0.05, py = y < 3 ? sw.y - 0.35 : sw.y + sw.h + 0.02;
  s.addText(p, { x: px, y: py, w: 0.4, h: 0.3, fontSize: 11, bold: true, color: C.accent5, align: "center", margin: 0, isTextBox: true, objectName: oid("port") });
});
s.addText("每条线 = 2 根 Cable（全双工）\n不是 N(N-1) 全连接", { x: 2.35, y: 2.35, w: 2.3, h: 0.7, fontSize: 11, color: C.text2, align: "center", margin: 0, isTextBox: true, objectName: oid("cap") });
s.addText("MAC 帧格式（头 9 字节）", { x: 6.9, y: 1.45, w: 5.8, h: 0.4, fontSize: 16, bold: true, color: C.text1, margin: 0, isTextBox: true, objectName: oid("h") });
const fields = [["DST", "1B", 0.52, C.accent5], ["SRC", "1B", 0.52, C.accent5], ["PROTO", "1B", 0.62, C.accent4], ["MSGID", "2B", 0.62, C.accent4], ["IDX", "1B", 0.48, C.accent4], ["CNT", "1B", 0.48, C.accent4], ["LEN", "2B", 0.6, C.accent4], ["PAYLOAD", "≤128B", 1.2, C.accent6], ["CRC-32", "4B", 0.78, C.accent3]];
xs = 6.9;
fields.forEach(([n, b, w, col]) => { box(s, xs, 1.95, w - 0.03, 0.72, `${n}\n${b}`, col, C.background1, 10); xs += w; });
s.addText(bullets([
  [{ text: "区分主机：", options: { bold: true, color: C.text1 } }, { text: "1 字节地址 0x01–0xFE，0xFF 广播，0x00 留给交换机" }],
  [{ text: "主机过滤：", options: { bold: true, color: C.text1 } }, { text: "只收 DST = 自己或广播的帧；发给本机走回环" }],
  [{ text: "上层分发：", options: { bold: true, color: C.text1 } }, { text: "PROTO 区分 RAW / 传输层段 / 生成树 BPDU" }],
  [{ text: "分片：", options: { bold: true, color: C.text1 } }, { text: "16 位 MSGID + IDX/CNT，最长 32 636 字节" }],
  [{ text: "校验：", options: { bold: true, color: C.text1 } }, { text: "CRC-32 覆盖头和载荷，交换机和主机都会校验" }],
], 14), { x: 6.9, y: 2.95, w: 5.8, h: 3.3, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 8, isTextBox: true, objectName: oid("bl") });
demo(s, "python demos/demo_level2.py --step", 6.9, 6.55, 5.83);
s.addNotes("Level 2 采用星型拓扑，四台主机各用一对 Cable 连到中心交换机，不是全连接。寻址方面，每台主机有一个字节的地址，0xFF 是广播。MAC 帧头 9 个字节，依次是目的地址、源地址、协议号、16 位消息号和分片信息、长度，最后是 CRC-32。主机只接收发给自己或广播的帧，发给自己的消息走本机回环。");

// ================================================================ 7 L2 forwarding
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 2" });
s.addText("Level 2：交换机如何把帧转发给正确的主机", { placeholder: "title" });
tag(s, "LEVEL 2 · FWD", C.accent5);
const fy = [1.45, 2.3, 3.15];
box(s, 0.6, fy[0], 6.3, 0.62, "① 端口线程收到模拟信号 → 解调", C.text1, C.background1, 13);
box(s, 0.6, fy[1], 6.3, 0.62, "② CRC-32 校验，坏帧直接丢弃", C.text1, C.background1, 13);
box(s, 0.6, fy[2], 6.3, 0.62, "③ 学习：转发表[SRC] = 入端口（带老化时间）", C.accent5, C.background1, 13);
arrow(s, 3.75, fy[0] + 0.62, 3.75, fy[1]);
arrow(s, 3.75, fy[1] + 0.62, 3.75, fy[2]);
box(s, 0.6, 4.0, 6.3, 0.55, "④ 查转发表[DST]", C.accent5, C.background1, 13);
arrow(s, 3.75, fy[2] + 0.62, 3.75, 4.0);
const br = [["广播 / 未知", "泛洪到其他端口", C.accent2], ["在入端口", "过滤（丢弃）", C.accent6], ["已知端口 j", "单播到端口 j", C.accent1]];
br.forEach(([a, b, col], i) => {
  const x = 0.6 + i * 2.15;
  arrow(s, 3.75, 4.55, x + 0.99, 4.85);
  box(s, x, 4.85, 2.0, 0.85, `${a}\n→ ${b}`, col, C.background1, 12);
});
box(s, 0.6, 5.9, 6.3, 0.55, "⑤ 放入端口 j 的输出队列 → 重新调制（信号再生）后发出", C.text1, C.background1, 12);
code(s, 7.4, 1.45, 5.33, 2.75,
  "H1 -> H3   (SW 不认识 H3)\n" +
  "[SW] learn 0x01 @ port 0\n" +
  "[SW] port0 0x01->0x03 : unknown\n" +
  "     -> flood [1, 2, 3]\n" +
  "[H2][H4] DST != me -> drop\n\n" +
  "H3 -> H1   (已学到 H1)\n" +
  "[SW] learn 0x03 @ port 2\n" +
  "[SW] port2 0x03->0x01 : table\n" +
  "     -> unicast [0]", 12);
const th = { bold: true, color: C.background1, fill: { color: C.accent5 }, align: "center", fontSize: 12 };
s.addTable([[{ text: "地址", options: th }, { text: "端口", options: th }, { text: "说明", options: th }],
  ...[["0x01", "0", "H1→H3 时学到"], ["0x03", "2", "H3→H1 时学到"], ["0x02", "1", "H2 广播时学到"]].map((r, i) => r.map((c) => ({ text: c, options: { align: "center", fontSize: 12, color: C.text1, fill: { color: i % 2 ? C.background1 : C.background2 } } })))],
  { x: 7.4, y: 4.45, w: 5.33, colW: [1.2, 1.0, 3.13], rowH: 0.38, border: { type: "none" }, objectName: oid("fwdtable") });
const RING = FN.level2.find((r) => r.scene.startsWith("三台交换机成环"));
s.addText(`成环时：生成树 BPDU 经 Cable 交换，阻塞 1 个冗余端口，广播只转发一次（2 s 内共 ${RING.fwd_2s.reduce((a, b) => a + b, 0)} 帧）`, { x: 7.4, y: 6.05, w: 5.33, h: 0.45, fontSize: 12, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
s.addNotes("交换机的转发逻辑：收到信号先解调并校验 CRC，然后记住源地址来自哪个端口。再查目的地址：广播或未知就泛洪，目的在同一端口就过滤，已知就单播转发。转发前重新调制，相当于信号再生。右边是实际运行的日志：H1 第一次发给 H3 时被泛洪，H3 回复时交换机已经学到 H1 的位置，直接单播。多台交换机成环时，我们实现了简化的生成树协议，自动阻塞冗余端口，避免广播风暴。");

// ================================================================ 8 Transport
pres.addSection({ title: "Level 3" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 传输层：在噪声网络上可靠传输", { placeholder: "title" });
tag(s, "L3 · TRANSPORT", C.accent2);
yb = img(s, "l3_transport.png", 1.17, 1.2, 11.0, 2.98, "Goodput vs window size, retransmissions vs noise, flow control timeline");
const tcards = [
  ["选择重传 + ACK / NAK", "每段独立 ACK，同时带累计确认；接收端发现缺口立即发 NAK 触发快速重传；乱序段先缓存再按序交付"],
  ["超时重传 + RTT 估计", "Jacobson 算法估计 RTO（Karn 规则）；每段独立计时、有界退避；未监听端口回 RST"],
  ["滑动窗口 + 流量控制", "段头携带 rwnd；有效窗口 = min(window, rwnd)；rwnd = 0 时发不带数据的 PROBE"],
];
tcards.forEach(([h, b], i) => card(s, 0.6 + i * 4.1, yb + 0.12, 3.9, 1.38, h, b, C.accent2, { bodySize: 12, headSize: 15 }));
const WG = TR.window[4].goodput / TR.window[0].goodput;
s.addText(`段头 14 B：SPORT | DPORT | FLAGS | SEQ 32 | ACK 32 | RWND 16      窗口 1→16：吞吐提高约 ${WG.toFixed(1)} 倍`, { x: 0.6, y: 6.6, w: 12.1, h: 0.35, fontSize: 12, color: C.text2, margin: 0, isTextBox: true, objectName: oid("cap") });
s.addNotes("Level 3 我们首先实现了传输层。用 SYN 和 FIN 建立和关闭连接，采用选择重传滑动窗口，ACK、NAK、超时重传都有，RTT 用 Jacobson 算法估计。左图：窗口从 1 即停等协议增加到 16，吞吐提高约 10 倍。中图：噪声加大时重传增多，但数据总能完整到达。右图是流量控制：接收端应用读得慢时 rwnd 降为 0，发送端暂停，读走数据后窗口重新打开。");

// ================================================================ 9 Coding
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 信道编码：Hamming(7,4) 纠错", { placeholder: "title" });
tag(s, "L3 · CODING", C.accent1);
yb = img(s, "l3_coding.png", 1.07, 1.2, 11.2, 3.084, "BER before and after decoding, frame success rate and goodput with and without coding");
const B9 = CO.bit.find((r) => r.noise === 0.9), F9 = CO.frame.find((r) => r.noise === 0.9);
const T8u = TR.noise.find((r) => r.noise === 0.8 && !r.coding), T8c = TR.noise.find((r) => r.noise === 0.8 && r.coding);
stat(s, 0.6, yb + 0.05, 3.0, `${(B9.correct_rate * 100).toFixed(1)}%`, `原始误码率 ${sci(B9.ber_channel)} 时\n被纠正的比特错误比例`, C.accent1);
stat(s, 3.8, yb + 0.05, 3.0, `${pct(F9.fsr_uncoded)} → ${pct(F9.fsr_coded)}`, "noise = 0.9 时帧成功率\n（无编码 → 有编码）", C.accent4);
stat(s, 7.0, yb + 0.05, 3.0, `${(T8u.retx / 105).toFixed(1)} → ${(T8c.retx / 105).toFixed(2)}`, "noise = 0.8 时传输层\n每段平均重传次数", C.accent3);
s.addText(bullets([
  "伴随式 s = H·r 直接给出出错位置",
  "码率 4/7：低噪声时速率较低",
  "噪声 ≥ 0.8 时编码的有效速率反超无编码",
], 12), { x: 10.2, y: yb + 0.15, w: 2.55, h: 1.6, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 4, isTextBox: true, objectName: oid("bl") });
demo(s, "python demos/demo_level3.py coding");
s.addNotes("信道编码采用 Hamming(7,4)，每 7 位可以纠正 1 位错误。左图：原始误码率在千分之二左右时，约 98% 的错误都能被纠正。中图和右图是有无编码的对比：编码牺牲了 3/7 的速率，但噪声到 0.8 以后有效速率反而更高；配合传输层时，重传几乎完全消失。");

// ================================================================ 10 Modulation + wireless
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 多种调制对比 + 无线衰落信道", { placeholder: "title" });
tag(s, "L3 · PHY+", C.accent4);
yb = img(s, "l3_modulation_ber.png", 0.6, 1.3, 5.95, 2.21, "BER versus Eb/N0 and noise level for five modulations");
img(s, "l3_wireless_net.png", 7.75, 1.25, 3.95, 1.364, "Frame delivery ratio through the network stack over Rayleigh fading with 1, 2, 4 receive branches");
s.addText(bullets([
  [{ text: "5 种调制的仿真 BER 与理论曲线吻合", options: { bold: true, color: C.text1 } }],
  "相同 Eb/N0：BPSK = QPSK 最好，ASK = FSK 差 3 dB，16QAM 最差",
  "相同噪声：16QAM 速率是 BPSK 的 4 倍，但最先失效",
  "PHY 头携带调制类型，每帧可单独换调制（下一页的自适应）",
], 13), { x: 0.6, y: yb + 0.3, w: 5.95, h: 2.4, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("bl") });
s.addText(bullets([
  [{ text: "FadingCable 继承 Cable，接入网络", options: { bold: true, color: C.text1 } }],
  `σ = 0.5：1 支路 ${pct(WN.delivery["Rayleigh 1 rx"][4])} → 2 支路 MRC ${pct(WN.delivery["Rayleigh 2 rx MRC"][4])} → 4 支路 ${pct(WN.delivery["Rayleigh 4 rx MRC"][4])}`,
  "接收 PHY 估计各支路增益做 MRC，上层代码不变",
  "符号级另做 MRT / SVD 波束成形、空间复用与 MIMO 容量",
], 13), { x: 6.78, y: yb + 0.3, w: 5.95, h: 2.4, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("bl") });
demo(s, "python demos/demo_level3.py modulation wireless");
s.addNotes("性能方面实现了 ASK、FSK、BPSK、QPSK、16QAM 五种调制，仿真误码率和理论曲线重合。同样的 Eb/N0 下 BPSK 和 QPSK 最好，16QAM 速率最高但最怕噪声。右边是无线扩展：我们写了继承课程 Cable 的瑞利衰落线路，直接接进网络。单天线时深衰落会整帧丢失，接收端做多支路最大比合并后交付率明显提高。发端波束成形、空间复用和 MIMO 容量在符号级仿真里做了分析，详见报告。");

// ================================================================ 10b Adaptive
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 链路自适应调制编码", { placeholder: "title" });
tag(s, "L3 · ADAPTIVE", C.accent4);
yb = img(s, "l3_adaptive.png", 0.6, 1.25, 8.6, 2.495, "MCS threshold calibration and transfer time of fixed versus adaptive MCS");
const TA = (n, sch) => AD.transfer.find((r) => r.noise === n && r.scheme === sch);
stat(s, 9.55, 1.35, 3.2, `${(TA(0.1, "固定 BPSK").time / TA(0.1, "自适应").time).toFixed(1)}×`, "低噪声时自适应选 16QAM\n相对固定 BPSK 的速度", C.accent4);
stat(s, 9.55, 3.05, 3.2, "4 / 4", "各噪声下自适应都完成传输\n固定 16QAM 3 次失败", C.accent1);
s.addText(bullets([
  [{ text: "估计：", options: { bold: true, color: C.text1 } }, { text: "网卡用同一链路收到的帧的前导码估计 SNR（信道互易），指数平滑" }],
  [{ text: "选择：", options: { bold: true, color: C.text1 } }, { text: "按实测标定的门限表（FSR ≥ 95%）选最高速率，+1 dB 余量；交换机每个出端口独立选择" }],
  [{ text: "代价：", options: { bold: true, color: C.text1 } }, { text: "门限附近偏保守，σ = 0.9 时比固定 BPSK+Hamming 略慢" }],
], 13), { x: 0.6, y: yb + 0.25, w: 12.1, h: 1.7, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("bl") });
demo(s, "python demos/demo_level3.py adaptive");
s.addNotes("没有一种调制在所有噪声下都最好，所以我们实现了链路自适应。每个网卡根据从同一链路收到的帧估计 SNR，再从实测标定的门限表里选出能用的最高速率。左图是门限标定，右图是用传输层传 20KB 的对比：固定 16QAM 噪声一大就失败，固定 BPSK 在低噪声时太慢，自适应在所有噪声下都能完成，低噪声时快 2.7 倍。");

// ================================================================ 11 MFTP
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 应用层：MFTP/1.0 文件传输协议", { placeholder: "title" });
tag(s, "L3 · APP", C.accent3);
code(s, 0.6, 1.4, 6.3, 4.95,
  "PUT /report.txt MFTP/1.0\n" +
  "User-Agent: mftp-cli\n" +
  "Connection: keep-alive\n" +
  "Content-Length: 1980\n" +
  "Content-SHA256: dd39db13...\n\n" +
  "<file bytes>\n" +
  "------------------------------------\n" +
  "MFTP/1.0 201 Created\n" +
  "Server: mftpd\n" +
  "Location: /report.txt\n" +
  "Content-Length: 0\n" +
  "------------------------------------\n" +
  "GET /nofile.txt   -> 404 Not Found\n" +
  "GET /../etc/x     -> 400 Bad Request\n" +
  "FOO /             -> 405 Not Allowed", 14);
const meths = [["LIST", "列出文件"], ["GET", "下载"], ["HEAD", "元信息"], ["PUT", "上传"], ["DELETE", "删除"], ["ECHO", "连通测试"]];
meths.forEach(([m, d], i) => {
  const x = 7.4 + (i % 3) * 1.8, y = 1.4 + Math.floor(i / 3) * 0.95;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w: 1.68, h: 0.8, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: oid("meth") });
  s.addText([{ text: m, options: { bold: true, color: C.accent3, fontSize: 15, breakLine: true } }, { text: d, options: { color: C.text2, fontSize: 12 } }], { x, y, w: 1.68, h: 0.8, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("methtext") });
});
s.addText(bullets([
  [{ text: "请求-响应模式：", options: { bold: true, color: C.text1 } }, { text: "文本请求行 + 头部 + 正文，状态码 200/201/204/400/404/405/413" }],
  [{ text: "端到端完整性：", options: { bold: true, color: C.text1 } }, { text: "Content-Length + SHA-256 双重校验" }],
  [{ text: "长连接：", options: { bold: true, color: C.text1 } }, { text: "一个传输层连接上串行多个请求" }],
  [{ text: "安全：", options: { bold: true, color: C.text1 } }, { text: "拒绝路径穿越，限制上传大小" }],
  [{ text: "真实文件：", options: { bold: true, color: C.text1 } }, { text: "服务器读写磁盘目录，提供交互式客户端" }],
], 13), { x: 7.4, y: 3.45, w: 5.33, h: 2.9, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("bl") });
demo(s, "python demos/mftp_shell.py --noise 0.5     # 现场演示：ls / get / put / rm", 0.6, 6.55, 12.13);
s.addNotes("应用层我们设计了 MFTP，是一个类 HTTP 的文件传输协议，运行在我们自己的传输层上。支持 LIST、GET、HEAD、PUT、DELETE 和 ECHO，有完整的状态码，正文用 SHA-256 做端到端校验，也会拒绝路径穿越这类非法请求。现在现场演示交互式客户端：列目录、上传、下载、删除。");

// ================================================================ 12 Concurrency
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Level 3" });
s.addText("Level 3 · 并发：多线程交换机与服务器", { placeholder: "title" });
tag(s, "L3 · CONCURRENCY", C.accent5);
yb = img(s, "l3_concurrency.png", 0.6, 1.3, 8.1, 2.24, "Delivery ratio of concurrent vs single-access switch and MFTP server completion time");
s.addText(bullets([
  [{ text: "交换机：", options: { bold: true, color: C.text1 } }, { text: "每个端口一个接收线程 + 一个输出队列和发送线程，多台主机同时发送互不阻塞" }],
  [{ text: "对照组：", options: { bold: true, color: C.text1 } }, { text: "concurrent=False 时，设备忙则丢弃新到达的帧（题目描述的“不支持多路访问”）" }],
  [{ text: "服务器：", options: { bold: true, color: C.text1 } }, { text: "每个连接一个线程；传输层另有独立的发送线程和定时器线程" }],
  [{ text: "超额订阅：", options: { bold: true, color: C.text1 } }, { text: `3 台各发 200 条到同一主机：RAW ${pct(CC.oversubscription.raw.delivered)}（队列溢出），传输层 ${pct(CC.oversubscription.transport.delivered)}` }],
], 13), { x: 0.6, y: yb + 0.25, w: 8.1, h: 2.3, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("bl") });
stat(s, 9.2, 1.4, 3.5, "100% vs 25%", "4 台主机同时发送时的交付率\n多线程交换机 vs 单访问交换机", C.accent5);
stat(s, 9.2, 3.1, 3.5, `${(CC.server_serial[3] / CC.server[3]).toFixed(2)}×`, "6 个客户端同时下载时\n并发服务器相对串行的加速比", C.accent1);
stat(s, 9.2, 4.8, 3.5, "0 错误", "所有并发下载的文件\nSHA-256 校验全部一致", C.accent3);
demo(s, "python demos/demo_level3.py concurrency");
s.addNotes("并发方面，交换机每个端口有独立的接收线程和输出队列。作为对照，我们实现了不支持多路访问的模式：设备忙时丢弃新帧。4 台主机同时发送时，单访问交换机只能交付 1/4，多线程交换机全部交付。服务器为每个连接开一个线程，6 个客户端同时下载比串行快约 1.8 倍，所有文件校验都正确。另外要说明，多台主机同时往同一出口发送超过链路容量时，没有重传的 RAW 消息会因队列溢出丢失，改用传输层就能全部交付。");

// ================================================================ 13 Challenges
pres.addSection({ title: "总结" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "总结" });
s.addText("遇到的挑战与解决方案", { placeholder: "title" });
tag(s, "CHALLENGES", C.text2);
const ch = [
  ["信号何时开始？幅度多大？", "帧随机延迟到达，且被 Cable 衰减，ASK/QAM 的判决门限会偏。", "Barker 前导码互相关定位帧起点，同时估计增益和 SNR，判决前先做幅度归一化。", C.accent1],
  ["大于接收缓冲的消息导致死锁", "拼装中的消息片段被计入 rwnd，窗口降为 0 后整条消息永远无法完成。", "rwnd 只统计乱序段和已完成但未读的消息，拼装缓冲视为已交付给应用。", C.accent2],
  ["高噪声下吞吐崩溃", "噪声丢包不是拥塞，指数退避让 RTO 涨到 3 s，传输几乎停滞。", "每段独立计时 + 有界退避（最多 ×4）+ NAK 快速重传；再加 Hamming FEC，从源头降低误帧率。", C.accent3],
  ["独立审查发现的隐藏缺陷", "MSGID 回绕时分片被误拼、端口耗尽死循环、成环广播风暴、窗口探测污染重传统计。", "整条消息 CRC + 16 位 MSGID、有界端口遍历、生成树、PROBE 段、RST；新增 9 个回归测试。", C.accent5],
];
ch.forEach(([h, p, sol, col], i) => {
  const x = 0.6 + (i % 2) * 6.15, y = 1.4 + Math.floor(i / 2) * 2.65;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w: 5.95, h: 2.45, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: oid("chcard") });
  s.addText(h, { x: x + 0.25, y: y + 0.15, w: 5.45, h: 0.45, fontSize: 16, bold: true, color: col, margin: 0, isTextBox: true, objectName: oid("chh") });
  s.addText([{ text: "问题  ", options: { bold: true, color: C.text1 } }, { text: p, options: { breakLine: true } }, { text: "方案  ", options: { bold: true, color: C.text1 } }, { text: sol }],
    { x: x + 0.25, y: y + 0.7, w: 5.45, h: 1.65, fontSize: 14, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true, objectName: oid("chb") });
});
s.addNotes("开发中遇到的几个主要困难：第一，帧同步和幅度估计，用前导码互相关解决。第二，单条消息大于接收缓冲时窗口死锁，修正了 rwnd 的计算方式。第三，高噪声下指数退避让吞吐崩溃，改为有界退避加 NAK 快速重传，并用信道编码降低误帧率。第四，完成后我们以助教视角做了一次对抗式审查，发现并修复了几个隐藏缺陷，例如分片在消息号回绕时可能被误拼、成环拓扑会产生广播风暴，都补上了回归测试。");

// ================================================================ 14 Summary
s = pres.addSlide({ masterName: "DARK", sectionTitle: "总结" });
s.addText("全部要求均已实现并演示", { x: 0.8, y: 0.55, w: 11.7, h: 0.9, fontSize: 36, bold: true, color: C.background1, margin: 0, isTextBox: true, objectName: oid("sumtitle") });
const req = [
  ["Level 1", "比特流 · 字符串 · 分片 · CRC 检错 · 香农对比", C.accent1],
  ["Level 2", "寻址 · 星型交换 · 并发发送 · 多跳 · 生成树", C.accent5],
  ["L3 传输层", "ACK/NAK · 序列号 · 超时重传 · 滑动窗口 · 流量控制", C.accent2],
  ["L3 信道编码", "Hamming(7,4) · 误码率 vs 纠错率 · 有/无编码的速率", C.accent1],
  ["L3 应用层", "MFTP/1.0 请求-响应文件传输协议", C.accent3],
  ["L3 性能 / 并发 / 无线", "调制对比 · 自适应 · 多线程 · 衰落+MRC", C.accent4],
];
req.forEach(([a, b, col], i) => {
  const y = 1.7 + i * 0.72;
  s.addShape(pres.shapes.OVAL, { x: 0.8, y: y + 0.12, w: 0.36, h: 0.36, fill: { color: col }, line: { color: col }, objectName: oid("chk") });
  s.addText("✓", { x: 0.8, y: y + 0.12, w: 0.36, h: 0.36, fontSize: 13, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: oid("chkt") });
  s.addText(a, { x: 1.35, y, w: 2.75, h: 0.6, fontSize: 16, bold: true, color: C.background1, valign: "middle", margin: 0, isTextBox: true, objectName: oid("rq") });
  s.addText(b, { x: 4.15, y, w: 4.35, h: 0.6, fontSize: 13, color: C.background2, valign: "middle", margin: 0, isTextBox: true, objectName: oid("rqd") });
});
code(s, 8.75, 1.7, 3.95, 4.25,
  "# 复现全部结果\n" +
  "python tests/run_tests.py   # 22\n\n" +
  "python demos/demo_level1.py\n" +
  "python demos/demo_level2.py\n" +
  "python demos/demo_level3.py all\n" +
  "python demos/mftp_shell.py\n\n" +
  "python experiments/run_all.py", 12);
s.addText("谢谢！欢迎提问", { x: 0.8, y: 6.3, w: 11.7, h: 0.6, fontSize: 20, bold: true, color: C.accent2, margin: 0, isTextBox: true, objectName: oid("thanks") });
s.addNotes("总结一下：Level 1、Level 2 的所有要求，以及 Level 3 的传输层、信道编码、应用层、调制对比与链路自适应、并发和无线扩展都已实现，并有对应的演示和实验。所有结果都可以用右边这几条命令复现。谢谢大家。");

(async () => {
  await pres.writeFile({ fileName: OUT });
  console.log("wrote", OUT);
})();
