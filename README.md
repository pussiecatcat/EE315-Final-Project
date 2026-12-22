# EE315 Final Project · 全栈网络通信系统

这是一个在 Python 进程中运行的通信网络仿真。主机间传输先把数据调制为波形，再调用课程提供的 `Cable.transmit()`。交换机接收并解调波形，校验 MAC 帧，查表后重新调制转发。本机回环直接交给本机上层。独立的调制、编码与多天线符号实验在下文单独说明。

[课程要求](ASSIGNMENT.md) · [报告 PDF](report/EE315_Final_Project_Report.pdf) · [报告 Word](report/EE315_Final_Project_Report.docx) · [展示 PPT](EE315_Final_Project_Presentation.pptx)

[VS Code 原生终端录屏 · 完整版](recordings/EE315_VSCode_Demo.mp4) · [比特流、分片与多主机精简版](recordings/EE315_VSCode_Core.mp4) · [章节和运行日志](recordings/README.md)

## 运行与演示

从仓库根目录运行。建议 Python 3.10 或更新版本。本次保存的 43 项测试均通过。以下命令使用 `-X utf8`，便于 Windows 终端显示中文。

```bash
python -m pip install -r requirements.txt
python -X utf8 tests/run_tests.py
python -X utf8 demos/demo_level1.py --step
python -X utf8 demos/demo_level2.py --step
python -X utf8 demos/demo_level3.py --step --seed 315 transport coding app
```

- Level 1 显示 61 位输入、3 位补位、前导码位置和恢复结果。随后展示字符串、938 B 分片重组以及带噪传输。现场每档 40 帧，正式噪声表每档 200 帧。最后一段读取保存的香农实验结果。
- Level 2 先观察 H1 给 H3 发消息时的未知单播泛洪，再看 H3 回复时的查表单播。其后演示广播、四主机同时发送、两台交换机级联和生成树防环。
- Level 3 的主讲演示依次传输 6,000 B、触发零窗口探测、比较有无编码的消息交付、用 MFTP 收发文件。`coding` 在星型网络每组发 30 条消息。正式编码实验在单链路每组发 150 帧，统计条件不同。
- `--step` 会在步骤间等待回车，去掉即可连续运行。`--seed N` 指定演示种子，默认 315。`--log=run.log` 可将本次输出同时写入新的 UTF-8 文本文件，已有的同名文件会保留。
- [完整答辩 PPT](EE315_Final_Project_Presentation.pptx) 含 17 页正文和 2 页隐藏附录，按 10 分钟编排。放映时，单击第 2 页左侧的章节编号可以跳转，单击各页左上角编号可返回目录。第 17 页可进入回归测试和复现资料。
- 两版都按 Level 1 点对点通信、Level 2 多主机交换、Level 3 可靠传输、Level 4 信道编码、Level 5 文件服务、拓展实验依次展示。按[课程评分说明](ASSIGNMENT.md)，展示第 3 至 5 章和拓展实验都计入课程 Level 3。
- 课堂展示可用 PowerPoint 的“幻灯片放映 → 自定义放映 → 五分钟课堂展示”，或用下文的 `--brief` 生成独立的 12 页课堂版（另有 2 页隐藏附录）。课堂版的讲解和演示合计按 4 分 30 秒安排，余下 30 秒留给操作和等待。课堂版第 8–10 页使用上方的 `--step` 命令连续演示可靠传输、信道编码和文件服务。
- 在 PowerPoint 放映模式下，单击右上角三角形可播放嵌入的 VS Code 录屏。两版的第 3、4、6 页依次播放比特流、分片和多主机通信。视频来自[精简录屏](recordings/EE315_VSCode_Core.mp4)的三个原始章节，播放时同步讲解。

```bash
python -X utf8 demos/demo_level3.py modulation wireless
python -X utf8 demos/demo_level3.py adaptive concurrency
python -X utf8 demos/demo_level3.py all
python -X utf8 demos/mftp_shell.py --noise 0.5
```

交互客户端在 H1 发起请求，H4 的文件目录是 `demos/server_files/`，下载存入 `demos/downloads/`。对含空格的路径加双引号。以下例子用新的远端文件名，`put` 会覆盖同名文件。

```text
ls
get hello.txt
put demos/downloads/hello.txt "lab notes.txt"
head "lab notes.txt"
get "lab notes.txt"
stats
quit
```

## 协议与代码

| 模块 | 实现和边界 |
|---|---|
| [PHY](netsim/phy.py) | 随机空闲、Barker-13 × 2 前导码、32 位头经 Hamming 编为 56 位、载荷、随机空闲。FFT 互相关定位起点，估计增益和 SNR。头部记录长度、调制、编码、补位数与 CRC-8。载荷可选 ASK、FSK、BPSK、QPSK、16QAM |
| [信道编码](netsim/coding.py) | CRC-8、CRC-32 和 Hamming(7,4)。每码字保证单错纠正，多错可能误纠。统计译码器翻转动作与原错纠正数时分别计数 |
| [MAC](netsim/mac.py) | 9 B 头，载荷至多 128 B，尾部 4 B CRC。RAW 消息超过 128 B 先加 4 B 整体 CRC，再分片，最多 255 片、32,636 B 原文。相同重复片忽略，同序号内容冲突或分片总数改变时重收 |
| [交换与网络](netsim/network.py) | 主机地址 0x01–0xFE，0xFF 广播，0x00 保留。建网时拒绝重复地址或设备名。交换机学习源地址，按目的地址转发，每端口独立收发。多交换机用简化生成树阻塞冗余端口。自适应模式按各出端口估计的信噪比选档 |
| [可靠传输](netsim/transport.py) | 自定义 RTP，序号、独立 ACK、累计确认、NAK、重传计时、滑动窗口和 PROBE。段头 13 B，默认 MSS 为 115 B。双方从 SYN 和 SYN-ACK 获取初始接收窗口 |
| [文件服务](netsim/app.py) | MFTP/1.0 支持 LIST、GET、HEAD、PUT、DELETE、ECHO，用 Content-Length 和 SHA-256 核对正文。支持中文和含空格文件名。单次上传限 256 KiB，超出返回 413 |
| [无线链路](netsim/wireless.py) | 在星型网络接入瑞利块衰落、最大比合并和理想信道信息下的 2×2 单流 SVD 预编码及合并。双流零迫检测与遍历容量只在符号级仿真中比较 |

字段括号内为字节数。

```text
MAC   DST(1) SRC(1) PROTO(1) MSGID(2) FRAGIDX(1) FRAGCNT(1) LEN(2) | PAYLOAD(≤128) | CRC-32(4)
RTP   SPORT(1) DPORT(1) FLAGS(1) SEQ(4) ACK(4) RWND(2) | DATA(≤115)
```

`send()` 等待整条消息的各段进入发送窗口，`flush()` 等待确认。各段由发送线程交给 MAC 时开始计时，已排队的重传段若被确认就跳过。若发送超时时还未发出任何段，只撤回该消息。部分已发出时复位连接，应用需要重新建连。`Network.stop()` 停止线路、交换机和传输层工作线程，唤醒阻塞中的调用。重新启动后应重新创建传输层与应用服务。

调用 `close(timeout=10)` 后，连接停止接受新消息，继续发送或重传已经接纳的数据。全部数据获确认后才发送 FIN。两个阶段共享同一个时限。若抛出 `ConnectionError_`，先区分数据未确认和 FIN 未确认。链路恢复且连接仍在重试时，可再次调用 `close()`，直接重发应用消息可能造成重复交付。决定放弃连接时调用 `abort()`。

`confirmed_stats(timeout)` 等待发送队列和未确认窗口清空，在同一把锁内核对已确认段数与新发段数，再返回计数副本。超时则明确报错。实验中接收端收到完整消息即结束交付计时，发送端额外等待 ACK 的用时单列为 `ack_wait_s`。

## 实验与结果核验

```bash
python -X utf8 tests/run_tests.py --save
python -X utf8 experiments/run_all.py
python -X utf8 tests/check_results.py
```

`--save` 写入测试名称与环境信息。`run_all.py` 依次用新进程运行八项实验，更新 [results](results/) 与 [figures](figures/)。本次 Windows 环境为 Python 3.14.6、NumPy 2.4.6、Matplotlib 3.11.0，八项合计 545.8 秒。`check_results.py` 仅读取数据，可直接核对仓库内的结果，也可在复跑后检查计数、逐段确认、速率、门限、分阶段计时与配对中位数。

| 记录 | 本轮观察 |
|---|---|
| [功能与检错](results/functional.json) | 938 B 原文加 4 B 整体 CRC 分成 8 片。七档噪声共 1,400 帧，未观察到通过校验但内容有误的帧 |
| [速率与容量](results/shannon.json) | 假设 B = fs/2，按每采样点实测 SNR 计算容量。12 个噪声点各扫描 24 种配置，每种 25 帧。非零最优值占容量的 10.54%–23.74%，σ = 2 时无成功交付 |
| [调制](results/modulation.json) | 比较五种调制在相同 Eb/N0 和相同噪声标准差下的 BER。固定符号速率时，BPSK、QPSK、16QAM 每符号分别携带 1、2、4 位 |
| [信道编码](results/coding.json) | σ = 0.9 时，20 万个信息位原错 468，纠正 463，新增 2，残余 7。原错纠正比例 98.93%，BER 净降 98.50%。帧成功率由 7/150 提高到 146/150，有效速率由 2.47 增至 30.28 kb/s |
| [传输](results/transport.json) | 星型网络传 8,000 B，窗口 1 和 16 的三轮中位有效速率为 14.14 和 116.96 kb/s，对应 8.27 倍。计时从建连后开始，到接收完整消息为止。等最后的 ACK 返回再统计重传。另测 12,000 B，σ = 0.8 时无编码和有编码重传 405 次与 5 次 |
| [并发](results/concurrency.json) | 四个发送端同时发送，多线程与单访问交换机分别交付 100% 和 25%。关闭按采样数计的等待后，三源突发汇聚中 RAW 交付 460/600，传输层交付 600/600，后者丢弃 0 帧，重传 0 次。两种服务器模式合计 78 次下载均核验通过，六客户端串行/并发用时比中位数为 2.64 |
| [无线网络](results/wireless_net.json) · [符号级](results/wireless.json) | 三主机星型网络 H1 → SW → H3，σ = 0.5 时单支路、双支路 MRC、四支路 MRC、2×2 SVD 的交付率分别为 41.3%、88.0%、100.0%、99.3%。四种配置在 σ = 0.4 下均传完并核对 20,000 B |
| [链路自适应](results/adaptive.json) | 141 B MAC 帧标定。自适应在四档噪声下均完成 20,000 B 传输。σ = 0.1 时四种方案各测三轮，固定 BPSK 与自适应用时比中位数 1.08，H1 发送采样点降幅中位数 69.5%，含控制帧。C 与 D 分别表示建连和数据阶段失败，上限 10 s 和 25 s |

窗口、噪声、无线和链路自适应对照共执行 63 次，59 次成功传输的 7,221 个新发数据段均已确认。另有 4 次固定方案超时，建连和数据阶段各 2 次，保留在 `adaptive.json`。重传副本与 FIN 不计入新发数据段。

全套实验结束后单独复测了流量控制时序。定时采样可能错过最后一个 ACK，因此在发送端收齐确认且接收端读完后再记录一次终态。三次复测均为 60/60 段已确认、0 段在途。报告图 7 采用 60 段的正式实验，窗口探测 29 次。完整版第 10 页和课堂版第 8 页回放的是录屏中的 8 条消息，缓冲区容量为 4 段，窗口探测 22 次。

实验公共初始种子 `EE315_SEED` 默认为 2024。功能实验固定 315，编码信息位和无线网络分别使用 11，自适应标定用 7。多线程调度会影响课程 `Cable` 的共享噪声随机流与墙钟时间。并发和低噪声自适应先算每轮配对比值，再取三轮中位数。表中数据对应随仓库保存的一轮，不能直接外推到其他机器与负载。

## 重建报告与演示文稿

在完成实验与结果核验后运行下列命令。重新生成会覆盖同名输出，如在 Office 中手工编辑过，请先另存。

```bash
python -m pip install -r requirements-report.txt
python -X utf8 report/make_figures.py
python -X utf8 report/build_report.py
python -X utf8 slides/capture_evidence.py
npm install --prefix slides --no-save --no-package-lock pptxgenjs@3.12.0
node slides/build_deck.js
```

报告使用 [模板](report/template.docx) 和 [中文图](report/figures/)。生成器查找本机 Office 的 `MML2OMML.XSL`，也可用环境变量 `MML2OMML_XSL` 指定位置。缺少样式表时公式会退回文本。建议使用安装了中文字体的环境，在 Word 中打开生成的 DOCX 后导出同名 PDF。
[文稿生成器](slides/build_deck.js) 从实验数据构建 6 张可编辑图表、12 张表格，逐行读取 6 段 Python 源码。完整版第 3、6、8、10、12、14 页分别给出帧同步、交换转发、重传计时、接收窗口更新、文件回读与逐跳选档的实现。建议安装华文中宋、微软雅黑和 Consolas。

只重建 PPT 时，安装上面指定版本的 PptxGenJS 后执行下列命令。可选的两个位置参数依次指定 PPTX 与备注 JSON 的输出路径。

```bash
node slides/build_deck.js
node slides/build_deck.js --brief
```

默认输出为 `EE315_Final_Project_Presentation.pptx` 和 `EE315_Final_Project_Brief.pptx`。两者都把精简录屏原样内嵌一次，按章节设置三个播放区间。从答辩包解压后可用原始 MP4 重建含录屏的版本。缺少 MP4 或指定 `--no-video` 时保留源码、图表、截图和动图，省略播放入口。

- [重放记录](slides/evidence.json) 由 [capture_evidence.py](slides/capture_evidence.py) 生成，包括波形及相关峰、分片冲突、首段和末次确认丢失、汉明码单错纠正和 MFTP 读写。完整版第 13 页将文件正文 1,980 B、含首部的 PUT 请求 2,198 B 和 20 个数据段逐层对应，第 12 页核对服务器落盘与下载结果。
- [两跳补充对照](slides/hop_trace.json) 在完整版第 14 页和课堂版第 11 页展示。运行 `python -X utf8 slides/capture_hops.py` 可复测，末尾可选加一个未使用的 JSON 文件名以保存结果。交换两跳的噪声标准差（0.1 和 0.6），每种排列用 315、316、317 三个种子配对。相对两跳固定 BPSK + Hamming(7,4)，逐跳选档使 20 个 PUT 数据段首次发送的两跳采样点总数降幅中位数达到 41.0%。统计含完整物理层波形，不计控制帧、重传和 GET。报告的 20,000 B 同噪声实验另计 H1 的发送采样点和传输用时。
- [排队计时对照](slides/timer_comparison.json) 保存完整版第 8 页和课堂版第 7 页修复前后的历史计数。运行重放脚本不会覆盖它。当前实现另由 `tests/run_tests.py` 中的 `test_queued_data_does_not_time_out_before_dispatch` 检查。
- [运行素材](slides/media/)中用于正文的有一张 VS Code 原始截图、五张由日志排版的图片和两段按记录回放的 GIF。首帧保留完整结果。动图放慢了事件过程，不能用播放时长计算链路时延。[摘录索引](slides/media/records.json) 记录来源、行号和独立复跑结果。
- 重建日志图片与动图可额外安装 `PySide6`、`imageio-ffmpeg`，再运行 `python -X utf8 slides/render_replay.py`。脚本逐行核对可用的[录屏日志](recordings/logs/)，只写入演示素材目录，保留原始截图和原视频。
