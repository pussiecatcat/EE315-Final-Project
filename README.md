# EE315 Final Project —— 从物理层到应用层的网络通信系统

所有比特都真正经过课程提供的 `Cable.transmit()`：每条链路由两根 `Cable` 组成全双工线路，交换机对每帧都做解调、校验，再重新调制后转发。

```
应用层   MFTP/1.0 （HTTP 风格的文件传输协议：LIST/GET/HEAD/PUT/DELETE/ECHO）      netsim/app.py
传输层   RTP：连接管理/RST + 序列号 + 选择重传 + ACK/NAK + 超时重传(RTT估计) + 流量控制/PROBE  netsim/transport.py
网络/交换 星型拓扑 + 自学习交换机（泛洪/过滤/查表、多线程端口）+ 生成树防环 + 链路自适应  netsim/network.py
链路层   MAC 帧(地址/协议/16 位 MSGID/分片) + CRC-32 + 整条消息 CRC 的分片重组        netsim/mac.py
物理层   ASK/FSK/BPSK/QPSK/16QAM + FFT 帧同步 + 增益/SNR 估计 + Hamming(7,4) + MRC   netsim/phy.py, coding.py
信道     cable.py（课程提供，未修改）；继承 Cable 的瑞利衰落/多支路线路；MIMO 符号级仿真  cable.py, netsim/wireless.py
```

## 快速开始

```bash
pip install -r requirements.txt          # 仅 numpy + matplotlib
python tests/run_tests.py                # 22 个测试
python demos/demo_level1.py              # Level 1 演示（--step 逐步回车，--seed N 固定随机种子，默认 315）
python demos/demo_level2.py              # Level 2 演示
python demos/demo_level3.py all          # Level 3：transport / coding / modulation / app / concurrency / adaptive / wireless
python demos/mftp_shell.py --noise 0.5   # 交互式文件传输客户端（现场演示）
python experiments/run_all.py            # 重新运行全部实验（约 4.5 分钟），结果写入 results/ 与 figures/
```

## 目录

| 路径 | 内容 |
|---|---|
| `cable.py` | 课程提供的信道类（原样） |
| `netsim/` | 协议栈实现 |
| `demos/` | 录屏 / 现场演示脚本 |
| `experiments/` | 性能实验脚本，结果在 `figures/`、`results/` |
| `tests/run_tests.py` | 单元 + 集成测试 |
| `report/` | 报告（PDF/DOCX）及其生成脚本 `make_figures.py`、`build_report.py` |
| `slides/build_deck.js` | PPT 生成脚本 |
| `ASSIGNMENT.md` | 题目原文（参考仓库最新版） |

## 关键设计

**物理层突发格式**：`[随机空闲][前导码 Barker-13×2, BPSK][PHY 头 32bit→Hamming 56bit][载荷][随机空闲]`
- 接收端用 FFT 在整段信号上搜索前导码（帧前任意偏移都能同步），同时估计信道增益 g（≈e^-0.1）和 SNR
- PHY 头：长度(16) | 调制方式(4) | 编码标志(1) | 末字节补位数(3) | CRC-8，用最鲁棒的 BPSK+Hamming 发送：任意长度比特流可精确恢复，每帧可单独选择调制编码
- 多天线：`receive_frame` 接受 (N_r, N) 信号，按各支路增益做最大比合并

**MAC 帧**：`DST(1) SRC(1) PROTO(1) MSGID(2) FRAGIDX(1) FRAGCNT(1) LEN(2) | PAYLOAD(≤128) | CRC-32(4)`
- 地址 0x01–0xFE 为主机，0xFF 为广播，0x00 保留给交换机控制帧；发给本机走回环
- 超过 MTU 的消息先附加 4 字节整条消息 CRC-32 再分片，重组后校验，防止 MSGID 回绕时不同消息的分片被误拼

**交换机**：自学习转发表（带老化）；广播或目的未知时泛洪，目的在入端口时过滤；每个端口独立的接收线程和输出队列。多台交换机时自动运行简化生成树（BPDU 经 Cable 交换），阻塞冗余端口。`concurrent=False` 时设备一次只能处理一帧，用作对比。

**链路自适应**（`PhyConfig(adaptive=True)`）：网卡用同一链路收到的帧估计 SNR（信道互易），按实测标定的 MCS 门限表选择调制编码；交换机每个出端口独立选择。

**传输段**：`SPORT DPORT FLAGS SEQ(32) ACK(32) RWND(16) | DATA`，FLAGS = SYN/ACK/FIN/NAK/EOM/DATA/PROBE/RST

**无线**：`FadingCable` 继承课程的 `Cable`，每个突发施加瑞利块衰落（实数等效模型）；`DiversityCable(n_rx)` 提供多支路接收，直接作为 `cable_cls` 接入任何拓扑。

**随机性**：`Cable` 使用 numpy 全局随机数。演示默认种子 315、实验默认 2024（`EE315_SEED` 可改）；单线程部分逐位可复现，多线程网络实验有统计范围内的小幅波动。

## 主要实验结论（figures/，数据在 results/）

| 图 | 结论 |
|---|---|
| `l1_shannon.png` | 离线遍历 24 种调制/编码配置的最优有效速率在 SNR −7～27 dB 内达到香农容量的 10–26%，始终低于容量；差距来自载波限制符号率、帧开销、Hamming 码离容量远 |
| `l3_modulation_ber.png` | 5 种调制的仿真 BER 与理论曲线吻合；相同 Eb/N0 下 BPSK=QPSK > FSK=ASK > 16QAM |
| `l3_coding.png` | 原始误码率 ≤7e-4 时 Hamming(7,4) 纠正全部错误；noise=0.9 时帧成功率从 7% 提升到 95%；noise ≥ 0.8 时编码的有效速率反超 |
| `l3_transport.png` | 窗口 1（停等）→16，吞吐提升约 10 倍；有编码时重传几乎消失；rwnd 流量控制时序 |
| `l3_adaptive.png` | 链路自适应在 4 个噪声水平下都完成传输，低噪声时比固定 BPSK 快 2.7 倍；固定 16QAM 3 次失败、固定 BPSK 在 noise=0.9 失败 |
| `l3_concurrency.png` | 单访问交换机交付 1/N，多线程交换机 100%（负载不超过出口容量时）；3 倍超额订阅时 RAW 交付 76%、传输层 100%；并发 MFTP 服务器比串行快约 1.8 倍 |
| `l3_wireless_net.png` | 瑞利衰落接入网络：noise=0.5 时 1 支路交付 63%，2 支路 MRC 97%，4 支路 99% |
| `l3_wireless.png` | 符号级：MRC/MRT/SVD 波束成形的分集增益（MRT 与 MRC 等价）、空间复用、MIMO 容量 |

## 报告与 PPT 的生成

```bash
pip install -r requirements-report.txt
python report/make_figures.py       # 报告插图（中文）
python report/build_report.py       # 基于电子系官方模板生成 DOCX，再用 Word 导出 PDF
cd slides && npm install pptxgenjs@3.12.0 && node build_deck.js
```
报告和 PPT 中的所有数字都从 `results/*.json` 读取。
