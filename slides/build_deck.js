// 生成 EE315 中文课程答辩。运行方式见 README。图表内嵌工作簿。源码从仓库读取，截图与动图取自本机实验。
const path = require('path');
const fs = require('fs');
const assert = require('assert').strict;
const pptxgen = require('pptxgenjs');
const Zip = require(require.resolve('jszip', {paths:[path.dirname(require.resolve('pptxgenjs'))]}));
const ROOT = path.resolve(__dirname,'..');
const READ = (...file) => JSON.parse(fs.readFileSync(path.join(ROOT,...file),'utf8'));
const [F,T,C,Q,S,W,A,TEST] = [
  'functional','transport','coding','concurrency','shannon',
  'wireless_net','adaptive','tests'
].map(f => READ('results',f+'.json'));
const {wave,file,fragments,gap,last_ack} = READ('slides','evidence.json');
const timer = READ('slides','timer_comparison.json');
const before = timer.before.after_verified_receipt, after = timer.after.after_verified_receipt;
assert.equal(before.acked, after.acked);
assert.equal(after.acked, Math.ceil(timer.setup.data_bytes/file.mss));
const [L,B] = [F.level1,F.level1.bitstream];
const f = (v,d=2) => Number(v).toFixed(d);
const pc = (v,d=1) => v==null?'—':f(100*v,d)+'%';
const num = v => v.toLocaleString('en-US');
const kb = (v,d=2) => f(v/1000,d);
const n2 = v => String(v).padStart(2,'0');
const point = (series,n) => series.find(t => t.noise===n);
const sum = xs=>xs.reduce((x,y)=>x+y,0);
const share = S.filter(r=>r.best>0).map(r=>r.best/r.capacity);
const bf = point(C.bit,.9), ff = point(C.frame,.9);
const win = n=>T.window.find(r=>r.window===n).goodput;
const gain = f(win(16)/win(1));
const burst = Q.burst;
const hopTrace = READ('slides','hop_trace.json');
function median(series){
  const s=[...series].sort((a,b)=>a-b);
  assert.ok(s.length);
  return (s[Math.floor((s.length-1)/2)]+s[Math.floor(s.length/2)])/2;
}
// PPT 专项实验。每个噪声方向、每个种子必须同时有对照组和逐跳选档组。
const hops = hopTrace.trials;
const pairs = hopTrace.pairs;
assert.equal(hops.length,12);
assert.equal(pairs.length,6);
assert.equal(new Set(pairs.map(p=>[p.seed,...p.sigma].join('/'))).size,6);
for (const r of hops) {
  assert.ok(r.same_mac_frames && r.sha256===file.sha256.sent && r.acked===file.segment_bytes.length);
  assert.ok(r.put===201 && r.get===200 && r.request_bytes===file.request_bytes);
  assert.equal(r.forward_samples,r.H1.samples+r['SW.p3'].samples);
  for (const [i,h] of [r.H1,r['SW.p3']].entries()){
    assert.equal(h.samples,sum(h.samples_by_seq));
    assert.equal(h.mode_by_seq.length,r.acked);
    assert.equal(h.samples_by_seq.length,r.acked);
    const chosen=r.adaptive && r.sigma[i]===.1?'16QAM':'BPSK+H';
    assert.ok(h.mode_by_seq.every(m=>m===chosen),'观察到新档位，请先更新逐跳选档对照表。');
  }
}
for (const pair of pairs) {
  const trial=hops.filter(r=>r.seed===pair.seed && String(r.sigma)===String(pair.sigma));
  assert.equal(trial.length,2);
  assert.equal(trial.find(r=>r.adaptive).forward_samples,pair.adaptive);
  assert.equal(trial.find(r=>!r.adaptive).forward_samples,pair.fixed);
}
const savedFraction=median(pairs.map(p=>1-p.adaptive/p.fixed));
assert.equal(savedFraction,hopTrace.median_saving);
// 与报告使用同一批传输记录。旧记录没有 ACK 等待时间，不能据此声称已确认。
// 交付耗时截止到接收端收齐数据，发送端的计数另等最后一份 ACK 返回后再读。
const ackRuns = [...T.window_trials,...T.noise,...Object.values(W.transport),
  ...A.trials.filter(r=>r.phase==='complete')];
const hasAck = TEST.passed.includes('test_confirmed_stats_wait_for_last_ack');
if(hasAck || ackRuns.some(r=>r.ack_wait_s!=null)){
  assert.ok(hasAck && ackRuns.length && ackRuns.every(r=>
    Number.isInteger(r.segments) && r.segments>0 && r.acked===r.segments &&
    Number.isFinite(r.ack_wait_s) && r.ack_wait_s>=0),
    '各组实验的确认统计不完整，请先核对 results/ 中的数据版本');
}
const group = '第 29 组';
const sha = file.sha256.sent.slice(0,16);
const projectTitle = '带噪信道下的多主机通信系统';
// 展示按项目功能分为五章。课程评分中，第三至第五章及拓展实验同属 Level 3。
// 两个版本共用分章表。章节编号、目录跳转与放映次序均从这里读取。
const chapters = [
  {tag:'Level 1', name:'点对点通信', subject:'同步、分片与容量', slides:[synchronizer,fragmentIntegrity,shannon]},
  {tag:'Level 2', name:'多主机交换', subject:'地址学习与帧转发', slides:[switchPath,scheduling]},
  {tag:'Level 3', name:'可靠传输', subject:'重传计时与流量控制', slides:[dispatchTimer,lossRecovery,windowAndFlow]},
  {tag:'Level 4', name:'信道编码', subject:'纠错代价与有效速率', slides:[codingTradeoff]},
  {tag:'Level 5', name:'文件服务', subject:'MFTP 上传与回读', slides:[fileIntegrity,messagePath]},
  {tag:'拓展', name:'拓展实验', subject:'逐跳选档与接收分集', slides:[hopSelection,adaptive,wireless]},
];
const detailed = new Set([scheduling,lossRecovery,messagePath,adaptive,wireless]);
const fullTalk = [coverSlide,overview,...chapters.flatMap(ch=>ch.slides),findings];
const shortTalk = fullTalk.filter(build=>!detailed.has(build));
const supplement = [checks, references];
const brief = process.argv.includes('--brief');
const args = process.argv.slice(2).filter(v=>v!=='--brief'&&v!=='--no-video');
const program = brief ? shortTalk : fullTalk;
const speaker = [], core = program.length, appendix = supplement.length;
const talk = program.concat(supplement);
const chapterMap = new Map();
for(const ch of chapters){
  ch.start=program.indexOf(ch.slides[0])+1;
  assert.ok(ch.start>2 && shortTalk.includes(ch.slides[0]));
  for(const slide of ch.slides){
    assert.ok(!chapterMap.has(slide));
    chapterMap.set(slide,ch);
  }
}
assert.equal(new Set(talk).size,talk.length);
const chapterAt=no=>chapterMap.get(talk[no-1]);
const sectionName=ch=>ch.tag==='拓展'?ch.name:ch.tag+'　'+ch.name;
const menuNumber=program.indexOf(overview)+1;
function targetName(to){
  if(to===menuNumber)return '返回项目目录';
  if(to===core)return '返回总结';
  if(to>core)return '查看附录 '+(to-core);
  return '转到'+sectionName(chapterAt(to));
}
// 取同一份原生录屏的三个章节。PowerPoint 的 trim 记录从头、从尾各略去的毫秒数。
// 文件在文稿内只保存一份，不重编码。未随项目分发录屏时仍可生成图文版本。
const videoPath=path.join(ROOT,'recordings','EE315_VSCode_Core.mp4');
const wantVideo=!process.argv.includes('--no-video') && fs.existsSync(videoPath);
const film=wantVideo?fs.readFileSync(videoPath):null;
const movieLength=82417;
if(film){
  assert.equal(require('crypto').createHash('sha256').update(film).digest('hex'),
    '22e9e97ed4742f00ecd54af91a0273124e085d8e98b71d8cea9a3aef3d7daf0f',
    '录屏版本已变化，请核对 MP4 章节时刻，或使用 --no-video 生成图文版。');
}
const clips=new Map([
  [synchronizer,{label:'比特流',start:0,stop:25750}],
  [fragmentIntegrity,{label:'消息分片',start:25750,stop:34083}],
  [switchPath,{label:'多主机通信',start:34083,stop:movieLength}],
]);
function chapterMovie(){ return film && clips.get(program[idx-1]); }
const nSeg=file.segment_bytes.length;
const sw4=mode=>Q.switch_trials.find(r=>r.senders===4&&r.concurrent===mode);
const r8=coding=>T.noise.find(t=>t.noise===.8&&t.coding===coding);
assert.ok(hasAck && B.n_bits===wave.input.length && wave.input===wave.recovered && L.string.ok);
assert.equal(wave.corr.indexOf(Math.max(...wave.corr)),B.start);
assert.equal(wave.decisions.map(x=>x>0?1:0).join(''),wave.bits);
assert.equal(Buffer.byteLength(file.header.join('\r\n')+'\r\n\r\n'),file.header_bytes);
assert.deepEqual(gap.arrivals.map(r=>r.seq),[1,2,0]);
assert.deepEqual(gap.receiver.filter(r=>r.flags==='ACK').map(r=>[r.seq,r.ack,r.rwnd]),
  gap.arrivals.map(r=>[r.seq,r.next,r.rwnd]));
assert.ok(gap.acked===3 && gap.retx===1 && gap.trigger==='NAK');
assert.ok(last_ack.receiver[1].lost && last_ack.duplicate===1 && last_ack.delivered===1);
assert.ok(fragments.mixed.bad_crc===1 && fragments.repeat.delivered.length===1);
assert.equal(sum(file.frame_bytes),file.request_bytes+nSeg*(file.rtp_header+file.mac_header+file.mac_crc));
assert.equal(file.request_bytes, sum(file.segment_bytes));
assert.equal(file.request_bytes, file.header_bytes+file.body_bytes);
assert.ok(Object.values(file.sha256).every(h=>h===file.sha256.sent));
assert.equal(file.segment_bytes.length,20);
assert.ok(file.segment_bytes.slice(0,-1).every(n=>n===file.mss));
assert.ok(file.frame_bytes.every((n,i)=>n===file.segment_bytes[i]+file.rtp_header+file.mac_header+file.mac_crc));
assert.equal(file.put,201);
assert.equal(file.get,200);
assert.equal(wave.start, B.start);
assert.equal(wave.seed,F.seed);
assert.equal(TEST.failed.length,0);
assert.ok(T.window.every(r=>r.verified) && F.level1.long.ok);
const P = new pptxgen();
P.layout = 'LAYOUT_WIDE';
P.title = projectTitle + (brief?'（五分钟展示）':'');
P.author = 'EE315';
P.subject = '数据通信与网络课程项目答辩';
P.company = 'EE315';
P.theme = {headFontFace:'STZhongsong',bodyFontFace:'Microsoft YaHei',lang:'zh-CN'};
// 使用 960 × 540 pt 画布。通篇沿用报告校标的深青与橙，橙色用于比较对象或差错。
const WHT='FFFFFF', INK='112F38', TEAL='00665E', ORG='B64D1F', SUN='D76630';
const MUTE='47616B', SLATE='365D74', FAINT='CEDCDB', PAL='E6F3F0', FOG='F0F5F5', WARM='FFF0E6';
const CN='Microsoft YaHei', TITLE='STZhongsong', SER='Cambria', MONO='Consolas';
const pt=(x,y,w,h)=>({x:x/72,y:y/72,w:w/72,h:h/72});
const chartData=[];
let s, idx=0, objects=0, section, pageTitle, sourceNote;
function id(name){return `${n2(idx)}-${++objects}-${name}`}
function tx(v,x,y,w,h,size,opt={}) {
  const {face=CN,col=INK,bold=false,align='left',vpos='middle',name='文字',link,...rest}=opt;
  const opts={...pt(x,y,w,h),fontFace:face,fontSize:size,bold,color:col,
    valign:vpos,align,margin:0,paraSpaceBefore:0,paraSpaceAfter:0,lang:'zh-CN',
    isTextBox:true,wrap:false,objectName:id(name),...rest};
  if(link) opts.hyperlink={slide:String(link),tooltip:targetName(link)};
  s.addText(v,opts);
}
function rect(x,y,w,h,fill,border=fill,rad=false){
  s.addShape(rad?P.ShapeType.ellipse:P.ShapeType.rect,{...pt(x,y,w,h),
    fill:{color:fill},line:{color:border,width:border===fill?0:.85},objectName:id('图元')});
}
function ln(x,y,X,Y,col=FAINT,size=1.2,arrow=false,dash=false){
  const line={color:col,width:size};
  if(arrow)line.endArrowType='triangle';
  if(dash)line.dashType='dash';
  s.addShape(P.ShapeType.line,{...pt(Math.min(x,X),Math.min(y,Y),Math.abs(x-X)||.001,Math.abs(y-Y)||.001),
    flipH:x>X, flipV:y>Y,line,objectName:id(arrow?'流向':'连线')});
}
function centered(v,x,y,w,h,size,opts={}){tx(v,x,y,w,h,size,{align:'center',...opts})}
function block(v,x,y,w,h,fill=PAL,col=TEAL,size=17,bold=true){
  s.addText(v,{...pt(x,y,w,h),shape:P.ShapeType.rect,fill:{color:fill},line:{color:fill,width:0},
    fontFace:CN,fontSize:size,bold,color:col,margin:0,align:'center',valign:'middle',
    paraSpaceAfter:0,paraSpaceBefore:0,wrap:false,lang:'zh-CN',objectName:id('报文字段')});
}
function sub(v,x,y,w,col=TEAL,size=18){
  tx(v,x,y,w,29,size,{bold:true,col,name:'小标题'});
}
function body(v,x,y,w,size=17,col=INK,dist=28){
  v.split('\n').forEach((line,i)=>tx(line,x,y+dist*i,w,dist,size,{col}));
}
// 章节标签兼作返回目录的链接。正文投影只用一行标题。
function begin(){
  idx++;
  const ch=chapterAt(idx);
  const name=ch?sectionName(ch):idx<=menuNumber?'项目概览':idx===core?'总结':'附录';
  if(name!==section){
    section=name;
    P.addSection({title:section});
  }
  s=P.addSlide({sectionTitle:section});
  s.background={color:WHT};
  s.hidden=idx>core;
}
function page(title,source){
  begin();
  pageTitle=title;
  sourceNote=source;
  const ap=idx>core, ch=chapterAt(idx);
  const ex=ch?.tag==='拓展';
  if(ch){
    tx(ex?'拓展实验':ch.tag,44,22,124,54,ex?25.6:30,
      {face:ex?TITLE:SER,bold:!ex,col:TEAL,name:'分章',link:menuNumber});
    ln(170,32,170,66,FAINT,1.45);
  }
  tx(title,ch?192:43,21,ch?514:620,54,ch?31.2:34,{face:TITLE,col:INK,name:'标题'});
  const chapter=ap?'附录 '+(idx-core):ch?(ex?'链路性能':ch.name):idx===core?'返回目录':'';
  const clip=chapterMovie();
  if(clip){
    const seconds=Math.round((clip.stop-clip.start)/1000);
    tx(`${chapter}　录屏 ${seconds} s`,637,35,213,32,15.5,
      {align:'right',col:MUTE,name:'章节'});
    sourceNote+='\nVS Code 录屏　EE315_VSCode_Core.mp4，'+(clip.start/1000).toFixed(3)+'–'+(clip.stop/1000).toFixed(3)+' s。';
  }else if(chapter)tx(chapter,717,35,198,32,15.5,
    {align:'right',col:MUTE,name:'章节',...(idx===core?{link:menuNumber}:{})});
  ln(45,85,915,85,TEAL,1.25);
  if(ap){
    tx(`返回第 ${core} 页`,786,490,128,29,14,{align:'right',link:core,col:TEAL,name:'返回总结'});
  }else{
    tx(`${idx} / ${core}`,838,491,77,29,15,{align:'right',col:MUTE,face:SER,name:'页码'});
  }
}
function note(seconds,words,cue='',detail=''){
  assert.ok(idx===speaker.length+1 && (idx>core ? seconds===0 : seconds>0),pageTitle);
  // 口播、操作提示和原始记录都在演讲者视图内，不占投影画面。
  if(chapterMovie())cue='单击右上角播放键，全屏播放本节实录。'+cue;
  const n={page:idx,title:pageTitle,section,seconds,words,cue,detail,source:sourceNote};
  speaker.push(n);
  const parts=[seconds?`主讲 ${seconds} 秒`:`附录 ${idx-core}`,words,cue&&`演示　${cue}`,
    detail&&`补充　${detail}`,sourceNote&&`出处　${sourceNote}`];
  s.addNotes(parts.filter(Boolean).join('\n\n'));
}
// 可编辑的三线表，首列左对齐，重点行使用浅底色。
function table(rows,x,y,widths,rh,opts={}){
  const {hi=[],warm=[],tint=[],size=16,head=size-1,left=[0],accent=[],mono=[],rowh=[]}=opts;
  const rule=(color,px)=>({type:'solid',pt:px,color});
  const data=rows.map((r,i)=>r.map((v,j)=>{
    const mark=hi.includes(i), a=warm.includes(i), shade=tint.includes(i), emph=accent.includes(j);
    const fill=i===0?WHT:mark?PAL:a?WARM:shade?FOG:WHT;
    const hide=rule(fill,0);
    const top=i===0?rule(INK,1.6):hide;
    const bot=i===0?rule(MUTE,1):i===rows.length-1?rule(INK,1.3):rule(FAINT,.6);
    return {text:String(v),options:{fontFace:mono.includes(j)&&i?MONO:CN,fontSize:i===0?head:size,
      align:left.includes(j)?'left':'center',valign:'middle',fill:{color:fill},
      color:i===0?MUTE:a?ORG:mark||emph?TEAL:INK,bold:i===0||mark||a||emph,
      border:[top,hide,bot,hide],margin:[.01,.07,.01,.07]}};
  }));
  s.addTable(data,{...pt(x,y,sum(widths),rowh.length?sum(rowh):rh*rows.length),
    fontFace:CN,fontSize:size,margin:0,lang:'zh-CN',autoPage:false,verbose:false,
    colW:widths.map(w=>w/72),rowH:rowh.length?rowh.map(h=>h/72):rh/72,
    align:'left',valign:'middle',paraSpaceAfter:0,paraSpaceBefore:0,
    border:{type:'none'},objectName:id('实验表')});
}
// 所有数值图均有内嵌工作簿。散点图用连续横轴，保留非等间隔的时间或 SNR。
function graph(kind,x,y,w,h,xs,data,opt={}){
  const {colors=[TEAL,ORG,SLATE],size=14,legend=data.length>1,
    xmax,xmin,xstep,min=0,max,step,axis='0',format='0.0',labels=false,
    dot=6,stroke=2.8,hide=false,alt='',...extra}=opt;
  const scatter=kind==='scatter';
  const series=data.map(([name,values])=>({name,labels:xs.map(String),values:values.slice()}));
  assert.ok(series.every(r=>r.values.length===xs.length && r.values.every(Number.isFinite)),alt);
  chartData.push([xs, ...data.map(r=>r[1])]);
  if(scatter)series.unshift({name:'X',values:xs.slice()});
  const opts={...pt(x,y,w,h),objectName:id('图表'),altText:alt,
    showTitle:false,showLegend:legend,legendPos:'b',legendColor:INK,legendFontFace:CN,legendFontSize:size,
    showLine:true,showValue:labels,showMarker:!!dot,barDir:'col',barGrouping:'clustered',
    chartColors:colors.slice(),showCatName:false,showLabel:false,showBorder:false,showCatAxisTitle:false,
    catAxisLineShow:!hide,catAxisLineColor:'91A7A7',catAxisLineSize:1,catAxisLabelFontSize:size,
    catAxisLabelFontFace:CN,catAxisLabelColor:MUTE,catAxisLabelPos:'low',catAxisHidden:hide,
    catAxisLabelRotate:0,catAxisMajorTickMark:'none',catAxisMinorTickMark:'none',catAxisMinVal:xmin,
    catAxisMaxVal:xmax,catAxisMajorUnit:xstep,catAxisCrossesAt:min,
    valAxisHidden:hide,valAxisLineShow:false,valAxisLabelFontFace:CN,valAxisLabelFontSize:size,
    valAxisLabelColor:MUTE,valAxisLabelPos:'low',valAxisLabelFormatCode:axis,valAxisMinVal:min,
    valAxisMaxVal:max,valAxisMajorUnit:step,valAxisMajorTickMark:'none',valAxisMinorTickMark:'none',
    catAxisLabelFrequency:1,catAxisLabelFormatCode:'0.##',
    dataLabelPosition:kind==='bar'?'outEnd':'t',dataLabelFormatCode:format,
    dataLabelColor:INK,dataLabelFontFace:CN,dataLabelFontBold:true,dataLabelFontSize:size,
    lineSize:stroke,lineDataSymbol:dot?'circle':'none',lineDataSymbolSize:Math.round(dot||2),
    lineDataSymbolLineSize:.65,lineSmooth:false,gapSizePct:62,
    catAxisTitleFontFace:CN,catAxisTitleFontSize:size,catAxisTitleColor:MUTE,
    catGridLine:{style:'none'},valGridLine:hide?{style:'none'}:{color:'D7E2E1',size:.8},
    ...extra};
  s.addChart(P.ChartType[kind],series,opts);
}
function caption(v,x,y,w,size=14.5){
  tx(v,x,y,w,27,size,{col:MUTE,name:'图注'});
}
const run3 = 'python -X utf8 demos/demo_level3.py --step --seed 315 transport coding app';
// 源码与运行记录使用同一份仓库。只删除公共缩进，保留实际行号与代码内容。
const material=READ('slides','media','records.json');
const records=material.excerpts;
for(const [key,rec] of Object.entries(records)){
  const source=path.join(ROOT,material.runs[rec.run].file);
  if(fs.existsSync(source)){
    const exact=fs.readFileSync(source,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/);
    assert.deepEqual(rec.lines,exact.slice(rec.first-1,rec.first-1+rec.lines.length),
      `请核对 ${key} 和 ${path.basename(source)} 的版本`);
  }
}
const mediaDir=path.join(ROOT,'slides','media');
const cropRects=new Map();
const rawLines=key=>records[key].lines.join('\n');
assert.ok(rawLines('bits').includes(wave.input) && rawLines('file').includes(sha));
assert.ok(rawLines('slices').includes('重组得到 '+L.long.bytes+' 字节，与原文一致: True'));
function code(file,first,last,x,y,width,opts={}){
  const {size=16,dy=23,mark=[],expect}=opts;
  const lines=fs.readFileSync(path.join(ROOT,file),'utf8').split(/\r?\n/).slice(first-1,last);
  assert.ok(lines.length===last-first+1 && lines.join('\n').includes(expect),
    `${file} 第 ${first}–${last} 行已变化，需重新核对源码片段`);
  const indent=Math.min(...lines.filter(l=>l.trim()).map(l=>l.match(/^ */)[0].length));
  rect(x,y,width,lines.length*dy+14,FOG);
  lines.forEach((line,i)=>{
    const n=first+i,active=mark.includes(n),yy=y+7+i*dy;
    if(active)rect(x,yy,width,dy,'D5EDE7');
    tx(String(n),x+4,yy,38,dy,size-2.2,{face:MONO,align:'right',col:MUTE,name:'源码行号'});
    const parts=line.slice(indent).split(/("[^"]*"|'[^']*'|#.*$|\b(?:if|elif|else|return|for|in|not|and|or|is|None|True|False|def|raise)\b|\b\d+(?:\.\d+)?\b)/g).filter(Boolean);
    const runs=parts.map((token,k)=>({text:token,options:{
      color:/^#/.test(token)?MUTE:/^["']/.test(token)?ORG:/^\d/.test(token)?'8C4D19':
        /^(if|elif|else|return|for|in|not|and|or|is|None|False|True|def|raise)$/.test(token)?TEAL:INK,
      bold:/^(if|elif|else|return|def|raise|for)$/.test(token)}}));
    if(runs.length)tx(runs,x+57,yy,width-63,dy,size,{face:MONO,name:'源码 '+file+' '+n});
  });
  sourceNote+=`\n源码摘录　${file} 第 ${first}–${last} 行。`;
}
// 直接嵌入原文件。仅对 VS Code 截图设置 PowerPoint 可还原的裁剪框。
function picture(file,x,y,width,alt,crop=null){
  const full=file.includes('/')?path.join(ROOT,file):path.join(mediaDir,file);
  const bytes=fs.readFileSync(full);
  const gif=file.endsWith('.gif');
  const [w,h]=gif?[bytes.readUInt16LE(6),bytes.readUInt16LE(8)]:[bytes.readUInt32BE(16),bytes.readUInt32BE(20)];
  const [a,b,c,d]=crop||[0,0,w,h];
  assert.ok(a>=0&&b>=0&&c<=w&&d<=h&&a<c&&b<d,file);
  const height=width*(d-b)/(c-a);
  if(crop){
    assert.ok(!cropRects.has(idx) && w===1920 && h===1080);
    cropRects.set(idx,[a/w,b/h,(w-c)/w,(h-d)/h].map(v=>Math.round(v*100000)));
  }
  const name=id(gif?'实验动图':'实验原图');
  s.addImage({data:`image/${gif?'gif':'png'};base64,`+bytes.toString('base64'),...pt(x,y,width,height),
    altText:alt,objectName:name});
  return height;
}

function coverSlide(logo){
  begin();
  pageTitle=projectTitle;
  sourceNote='封面波形取自 slides/evidence.json 中 BPSK 载荷的前 8 位，噪声标准差 σ = 0.3。';
  s.addImage({data:'image/png;base64,'+logo,...pt(46,32,194,49.2),altText:'南方科技大学',objectName:'课程模板校标'});
  tx('EE315  数据通信与网络',548,32,365,31,17.5,{align:'right',col:TEAL,bold:true});
  tx('课程项目答辩',618,62,295,25,16,{align:'right',col:MUTE});
  centered(projectTitle,42,132,876,87,46.5,{face:TITLE,name:'标题'});
  graph('line',37,244,884,113,wave.tx.map((_,i)=>i),[['接收信号',wave.rx],['发送信号',wave.tx]],
    {colors:[SUN,TEAL],dot:0,stroke:2.0,legend:false,min:-1.85,max:1.85,hide:true,
      alt:'BPSK 载荷前八位的实际收发波形，噪声标准差为 0.3。'});
  ln(361,378,389,378,TEAL,2);ln(496,378,524,378,SUN,2);
  tx('发送波形',396,365,94,26,14.5,{col:MUTE});
  tx('接收波形',531,365,94,26,14.5,{col:MUTE});
  centered(group,45,448,870,39,18,{name:'组员'});
  note(brief?8:12,brief?'我们是第 29 组，项目是在带噪信道上实现四台主机间的文件传输。':
    '我们是第 29 组。我们用课程提供的 Cable 搭建了四主机星形网络，在带噪的两跳链路上传输文件，并检查服务器实际保存的内容。');
}

function overview(){
  page('项目结构与实验拓扑',
    '课程分级见 ASSIGNMENT.md。星形网络取自 slides/capture_hops.py，上传字节数和分段记录见 slides/hop_trace.json 与 slides/evidence.json。');
  // 目录只显示本版实际放映的项目，保留相同的六个章节入口。
  sub('项目章节',46,108,216);
  tx('主要内容',286,108,200,29,17,{bold:true,col:TEAL});
  ln(45,146,487,146,INK,1);
  chapters.forEach((ch,i)=>{
    const y=147+46*i, ext=ch.tag==='拓展';
    const text=ext?(brief?'异构链路':'链路性能'):ch.name;
    tx(ext?'拓展实验':ch.tag,47,y+1,97,44,ext?17.4:19.5,
      {face:ext?CN:SER,col:TEAL,bold:true,link:ch.start,name:'目录入口'});
    tx(text,151,y,130,45,17.7,{col:INK,bold:true});
    tx(ext && brief?'逐跳调制与编码选择':ch.subject,286,y,206,45,16.1,{col:INK});
    ln(45,y+46,487,y+46,i===5?INK:FAINT,i===5?1:.8);
  });
  sub('四主机星形网络',530,108,385);
  ln(530,146,915,146,INK,1);
  const sx=722;
  block('H2',sx-39,163,78,32,FOG,MUTE,16.4);
  block('H3',sx-39,312,78,32,FOG,MUTE,16.4);
  ln(sx,196,sx,231,MUTE,1.3);
  ln(sx,276,sx,311,MUTE,1.3);
  tx('p1',sx+10,197,58,31,14.4,{face:MONO,col:MUTE});
  tx('p2',sx+10,277,58,31,14.4,{face:MONO,col:MUTE});
  block('H1',532,233,76,41,TEAL,WHT,18.5);
  block('SW',sx-42,233,84,41,INK,WHT,18.5);
  block('H4',836,233,76,41,TEAL,WHT,18.5);
  ln(610,253,678,253,TEAL,2.2,true);
  ln(766,253,834,253,TEAL,2.2,true);
  centered('p0',609,218,70,28,14.8,{face:MONO,col:TEAL});
  centered('p3',765,218,70,28,14.8,{face:MONO,col:TEAL});
  centered('客户端',522,276,96,26,15.1,{col:MUTE});
  centered('服务器',826,276,96,26,15.1,{col:MUTE});
  tx('PUT /report.txt',531,354,378,32,18.5,{face:MONO,col:TEAL,bold:true});
  tx(`${num(file.body_bytes)} B 文件，${num(file.request_bytes)} B 请求，${nSeg} 个数据段`,531,387,387,34,16.3);
  ln(45,446,915,446,FAINT,1);
  tx('课程分级',46,454,110,34,15.5,{col:TEAL,bold:true});
  tx('前两章对应课程 Level 1 和 Level 2。第 3 至 5 章及拓展实验归入课程 Level 3。',155,454,758,34,15.3,{col:MUTE});
  note(brief?16:22,
    brief?'从两台主机收发比特开始，接入交换机，再加入可靠传输和信道编码。最后由 H1 上传文件到 H4，比较两跳分别选档的效果。':
      '四台主机各通过一条独立链路连接交换机。我们先验证单条链路，再看交换机如何找到目的端口。接着用重传和纠错处理丢帧，最后由 H1 发起一次文件上传。拓展实验仍沿用这条传输路径，改变两段链路的噪声。',
    '单击左侧章节编号可跳转，点击正文页左上角的章节编号可返回本页。',
    '本组把课程 Level 3 的扩展功能按传输、编码和应用分章，另列拓展实验。四个主机地址依次为 0x01 至 0x04。图中突出显示文件上传方向，所有链路均支持双向收发。');
}

function messagePath(){
  page('上传请求的逐层封装',
    'slides/evidence.json 中 H1 到 H4 的 PUT 请求。按段序号去重，不计握手、确认和重传。');
  const boxW=237, X=[49,361,674];
  for(const [j,title] of ['H1　客户端','SW　交换机','H4　服务器'].entries()){
    centered(title,X[j],110,boxW,35,19,{bold:true,col:j===1?ORG:TEAL});
  }
  const host = [
    ['MFTP　上传 report.txt','发送窗口与分段','MAC　封装与校验','信号调制'],
    ['MFTP　写入并校验','按序重组与确认','MAC　帧校验','信号解调']
  ];
  for(const [j,start] of [X[0],X[2]].entries()) {
    host[j].forEach((v,k)=>{
      const y=157+k*63;
      block(v,start,y,boxW,41,k===3?TEAL:PAL,k===3?WHT:TEAL,17,k===3);
      if(k!==3)ln(start+118,j?y+61:y+43,start+118,j?y+43:y+61,TEAL,1.5,true);
    });
  }
  block('帧校验与地址学习',X[1],220,boxW,41,WARM,ORG,16.5,false);
  block('出端口排队与选档',X[1],283,boxW,41,WARM,ORG,16.5,false);
  block('解调',X[1],346,108,41,INK,WHT,16);
  block('再调制',X[1]+129,346,108,41,INK,WHT,16);
  ln(479,263,479,281,ORG,1.5,true);
  ln(415,344,415,333,ORG,1.4);
  ln(415,333,345,333,ORG,1.4);ln(345,333,345,240,ORG,1.4);ln(345,240,359,240,ORG,1.4,true);
  ln(544,326,544,344,ORG,1.4,true);
  ln(288,367,359,367,INK,2,true);ln(600,367,672,367,INK,2,true);
  centered('Cable',287,370,73,26,14,{face:SER,col:MUTE});
  centered('Cable',599,370,74,26,14,{face:SER,col:MUTE});
  ln(47,419,914,419,FAINT,1);
  tx('PUT /report.txt',49,432,195,35,19,{face:MONO,bold:true,col:TEAL});
  tx(`${num(file.body_bytes)} B 正文 ＋ ${file.header_bytes} B 请求行与首部 ＝ ${num(file.request_bytes)} B`,246,433,417,34,17.2);
  tx(`${nSeg} 段　${nSeg-1} × ${file.mss} B ＋ ${file.segment_bytes.at(-1)} B`,662,432,247,35,17.4,{align:'right',face:SER,bold:true,col:TEAL});
  note(22,`刚才的 ${num(file.body_bytes)} 字节文件，加上请求行与首部后共有 ${num(file.request_bytes)} 字节。每段最多承载 ${file.mss} 字节，因此分成 ${nSeg} 段。交换机在每个出口重新调制，下一组实验就从这两次调制入手。`,'',
    '每一跳都调用课程提供的 Cable.transmit()。主机的 netsim/app.py 构造 MFTP 报文，transport.py 留出 13 B 段头，128 B 的 MAC 载荷还可容纳 115 B 数据。network.py 的交换机对帧校验、查表和排队，phy.py 在对应出口重建采样数组。端到端的 ACK 与 EOM 由主机处理。');
}

function synchronizer(){
  page('帧同步与信噪比估计',
    'netsim/phy.py 的 PhyLayer._sync。波形与互相关来自 slides/evidence.json。VS Code 运行截图对应 recordings/logs/L1.log 第 5–16 行。');
  sub(`归一化互相关　峰值索引 ${B.start}`,45,103,329);
  graph('scatter',36,132,327,121,wave.corr.map((_,i)=>i),[['归一化幅度',wave.corr],['门限',wave.corr.map(()=>.7)]],
    {min:0,max:1.1,step:.5,axis:'0.0',xmin:0,xmax:120,xstep:20,dot:0,stroke:1.7,legend:false,size:12,
      alt:'横轴为候选起点。首次达到门限 0.7 的索引为 47，局部峰值在 51。'});
  tx('netsim/phy.py     PhyLayer._sync',386,102,529,28,16.1,{face:MONO,bold:true,col:TEAL});
  code('netsim/phy.py',276,279,386,138,529,{size:16.2,dy:22.4,mark:[277,279],expect:'0.7 * peak'});
  picture('bits.png',45,261,870,'种子 315，61 位载荷逐位恢复。接收端在采样点 51 定位前导码，估计 SNR 为 6.6 dB。',[450,229,1772,574]);
  note(brief?29:42,`载荷中可能再次出现相同的前导序列。我们先找第一个达到峰值七成的位置，再把搜索限制在一个前导码长度内。这个样本起点在 ${B.start}，${B.n_rx} 位全部恢复。用前导码残差估出的信噪比为 6.6 分贝，后续选档也使用这个估计。`,
    '在实录中指认前导码起点和错误计数。回到本页，对照橙色门限与第 277、279 行。',
    `本次噪声标准差为 0.3。横轴从零开始，最早达到门限的索引为 ${wave.first_crossing}，局部峰值比它晚 ${B.start-wave.first_crossing} 个采样点。实现还检查归一化相关系数。Cable 由收发数组计算的 SNR 为 ${f(B.snr_db)} dB，接收机根据已知前导码与估计增益计算残差，得到 6.6 dB。两者信息来源不同。测试 test_sync_large_offset_and_preamble_in_payload 另覆盖了载荷重复前导码的情形。`);
}

function fragmentIntegrity(){
  page('分片重组与消息级完整性',
    'recordings/logs/L1.log 第 34–52 行。冲突试验由 slides/capture_evidence.py 经 netsim/mac.py 的 Reassembler.add 独立重放。');
  const rows=records.slices.lines;
  const stamp=t=>Math.round(parseFloat(t.match(/\[\s*([\d.]+)s\]/)[1])*1e3);
  const first=rows.find(v=>v.includes('TX [RAW'));
  const final=rows.filter(v=>v.includes('RX [RAW')).at(-1);
  const span=stamp(final)-stamp(first);
  assert.equal(span,30);
  sub(`${L.long.bytes} B 原文与 4 B 整体校验码`,45,100,468);
  tx('首片发送至末片接收　'+span+' ms',531,102,381,26,15.4,{align:'right',col:MUTE});
  picture('fragments.gif',45,134,870,'八片并行收发日志的相对时刻。前七片各 128 B，末片 46 B。');
  ln(45,307,915,307,FAINT,1);
  sub('同一消息号的混片试验',45,317,312);
  body('两条 300 B 消息各分成三片。\n混合序列 A0、B1、A2 中，\n每帧 CRC 都通过，重组后的\n消息未通过整体校验。',45,355,312,16.2,INK,27);
  const tests=[fragments.repeat,fragments.conflict,fragments.mixed];
  table([['到达次序','重组处理','交付'],
    ...tests.map((r,i)=>[r.order.join(' → '),['忽略重复片','重建缓存','整体校验失败'][i],r.delivered[0]||'丢弃'])],
    368,322,[256,176,115],37.7,{size:16.1,head:15.1,warm:[3],left:[0,1]});
  note(brief?18:40,`这份 ${L.long.bytes} 字节的消息分八片，接收端重组后逐字节一致。我们又把两条同号消息的分片混在一起。三个片号齐全，每帧也合法，最后由消息级校验发现了混片。`,
    '先看录屏中的末片长度和重组结果，再指表格最后一行。上方动图按原日志慢放。',
    '正常分片和下方的三组异常输入是独立试验。RAW 的缓存键由源地址、协议号和消息号组成。相同重复片忽略，片数改变或同序号片内容冲突时清空旧缓存。整体 CRC 用于检测本次混片，仍存在漏检可能。30 ms 来自两条日志的时间戳之差，包含调度和处理时间。');
}

function shannon(){
  page('有效速率与香农容量',
    'results/shannon.json。逐个噪声点取 24 组测试配置的最高有效速率。容量采用 Shannon (1948) 定理 17，B = 500 kHz。');
  const snr=[...S].reverse();
  const best=S.reduce((p,r)=>r.best/r.capacity>p.best/p.capacity?r:p);
  const peak=S.reduce((p,r)=>r.best>p.best?r:p);
  sub('有效速率与香农容量（Mb/s）',45,111,496);
  graph('scatter',36,149,481,246,snr.map(r=>r.snr_db),
    [['实测最高有效速率',snr.map(r=>r.best/1e6)],['香农容量',snr.map(r=>r.capacity/1e6)]],
    {xmin:-10,xmax:30,xstep:5,max:5,step:1,size:13.5,alt:'12 档噪声下，最高有效速率在高信噪比端趋近 0.70 Mb/s。'});
  centered('实测信噪比（dB）',43,395,466,28,15,{col:MUTE});
  sub('各测点的最优配置',539,111,369);
  const sample=[.7,.35,.25,.12,.05].map(n=>point(S,n));
  const mode=r=>r.best_cfg.split('/')[0].toUpperCase().replace('QAM16','16QAM')+(r.best_cfg.endsWith('H74')?' + H':'');
  table([['SNR (dB)','调制与编码','点/符号','kb/s'],
    ...sample.map(r=>[f(r.snr_db,1),mode(r),r.best_cfg.split('sps')[1].split('/')[0],kb(r.best,1)])],
    539,151,[87,131,80,78],32.5,{size:15.2,head:14.2,hi:[3],left:[]});
  body(`在 ${f(best.snr_db,1)} dB 处，速率占容量的 ${pc(best.best/best.capacity,2)}。\n最高有效速率为 ${kb(peak.best,1)} kb/s，出现在\n${f(peak.snr_db,1)} dB 处，占该点容量的 ${pc(peak.best/peak.capacity)}。`,539,359,379,15.6,INK,25);
  ln(45,447,915,447,FAINT,1);
  caption('12 档噪声，每档 24 种配置，每种发送 25 帧。带宽取 500 kHz，H 表示 Hamming(7,4)。',45,458,876,15.1);
  note(brief?15:36,`每个噪声点各测二十四种配置。最高有效速率约为 ${kb(peak.best,0)} kb/s，容量利用率的峰值则出现在 ${f(best.snr_db,1)} 分贝，达到 ${pc(best.best/best.capacity,2)}。`,'',
    '横轴使用实测信噪比。每个点的有效速率只计算成功交付的载荷位数，分母是信道占用时间。高信噪比端选到每符号 4 个采样点的 16QAM 后，帧开销和配置上限限制了速率。容量按 B log₂(1 + SNR) 计算。该曲线是离线扫描的最佳实测值，运行时选档另用每符号 16 点的标定表。');
}

function switchPath(){
  page('星形网络中的地址学习与转发',
    'netsim/network.py 的 Switch._process。日志摘自 recordings/logs/L2.log 第 12–14、26–28 行。报文头字段取自 netsim/mac.py。');
  tx('MAC 帧头　9 B',45,98,138,31,16.1,{bold:true,col:TEAL});
  let x=184;
  for(const [label,w] of [['目的 1 B',99],['源 1 B',83],['协议 1 B',97],['消息号 2 B',125],['片号 1 B',106],['片数 1 B',106],['长度 2 B',115]]){
    block(label,x,97,w-2,34,FOG,INK,14.6,false);x+=w;
  }
  tx('netsim/network.py     Switch._process',46,135,518,27,15.8,{face:MONO,col:TEAL,bold:true});
  code('netsim/network.py',459,466,45,164,480,{size:15.1,dy:17.45,mark:[461,466],expect:'j = self._lookup(f.dst)'});
  const pos=[[556,151],[818,151],[556,251],[818,251]];
  for (let i=0;i<pos.length;i++){
    const [u,v]=pos[i],active=i===0||i===2;
    block('H'+(i+1)+'   p'+i,u,v,97,33,active?TEAL:FOG,active?WHT:MUTE,15.4);
    const px=u+(i%2===0?98:0),py=v+16.5,at=i%2===0?696:777,mid=i<2?205:231;
    if(i===0)ln(px,py,at,mid,TEAL,1.9,true);
    else ln(at,mid,px,py,active?TEAL:ORG,1.8,true);
  }
  block('SW',696,198,81,40,INK,WHT,16.4);
  centered('首帧 H1 → H3，p1、p3 上的副本由主机丢弃。',535,293,393,26,14.8,{col:MUTE});
  picture('flood.png',45,325,870,'H1 发给 H3，交换机先记下 H1 位于 p0，再向 p1、p2、p3 泛洪。');
  picture('reply.png',45,408,870,'H3 的回复查表命中，只从 p0 发给 H1。');
  note(brief?51:53,'四台主机各占一个端口，地址写在帧头的前两个字节。第一帧由 H1 发给 H3，交换机从源地址学到 H1 在零号口。目的地址还没有记录，所以向其余三个端口泛洪。H3 回复时，表里已有 H1 的记录，回复只发到零号口。后面是广播、并发和级联。最后把三台交换机连成环，选出根桥并阻塞冗余端口，广播只交付一次。',
    '观察初始空表、首发与回复的端口列表。回到本页后，上下两条记录分别对应第 461 行和第 466 行。',
    '交换机先验证帧校验码，通过后才学习地址。若查表发现出口即入口，则直接过滤。端口表用锁保护，简化生成树的控制帧单独处理。四台主机地址为 0x01 至 0x04，0xFF 为广播。');
}

function scheduling(){
  page('并发接收与出口排队',
    'netsim/network.py 中的 Switch._rx_loop、_process、_tx_loop。数值来自 results/concurrency.json 的 switch_trials 与 burst。');
  sub('多源汇聚时的消息交付率',45,109,455);
  graph('bar',35,152,465,230,Q.senders,[['各端口独立收发',Q.concurrent],['单访问对照',Q.blocking]],
    {max:1,step:.25,axis:'0%',size:13.7,alt:'每台主机发送 20 条。4 台发送时两种配置分别交付 80 和 20 条。'});
  centered('同时发送的主机数',41,380,448,27,14.8,{col:MUTE});
  body(`4 台主机各发 20 条。单访问对照忙时丢弃 ${sw4(false).busy_drop} 帧，\n独立收发模式交付 ${sw4(true).verified}/80 条，未启用传输层重传。`,46,422,462,15.4,INK,25);
  sub('共享出口的并发控制',529,109,387);
  const ys=[155,202,249];
  ys.forEach((y,i)=>{
    block('p'+i+'　接收',530,y,103,34,PAL,TEAL,15.6,false);
    ln(635,y+17,692,219,TEAL,1.35,true);
  });
  block('查表',694,199,66,40,INK,WHT,15.6);
  ln(763,219,794,219,INK,1.6,true);
  block('p3 队列',796,199,116,40,TEAL,WHT,16);
  centered('256 帧',796,248,116,27,14.5,{col:MUTE});
  tx('三源突发　每台主机 200 条',529,307,390,28,16.3,{bold:true,col:TEAL});
  table([['发送方式','正确交付','队满丢弃'],
    ['RAW',`${burst.raw.verified}/600`,burst.raw.queue_drop],
    ['可靠传输',`${burst.transport.verified}/600`,burst.transport.queue_drop]],
    528,348,[142,126,118],34.6,{hi:[2],size:15.9,head:14.9});
  caption('此组关闭按采样点数计算的发送等待。',530,459,386,14.1);
  note(36,'交换机按入口并行接收，同一出口仍然排队发送。左边的四源试验中，独立收发消除了单访问模式的忙时丢弃。再提高瞬时负载，右边的三源突发试验仍能把输出队列填满。由发送窗口限制在途数据后，六百条都通过了核验。','python -X utf8 demos/demo_level3.py concurrency',
    '左图每个规模测一次，σ = 0.1。右表是另一组 σ = 0.2 的集中突发试验。RAW 队满丢弃 140 帧，可靠组的数据重传为 0 次。两种发送方式有不同的节流和确认机制，此处只报告两种配置的观察结果。');
}

function hopSelection(){
  page('异构链路上的逐跳选档',
    '补充对照，slides/capture_hops.py 与 slides/hop_trace.json。表中为种子 315 的逐帧测量。选档依据见 netsim/network.py 的 NIC.receive、NIC.choose_mcs 及 netsim/phy.py 的 MCS_TABLE。');
  tx('netsim/network.py     NIC.choose_mcs',45,104,560,27,16.4,{face:MONO,col:TEAL,bold:true});
  code('netsim/network.py',130,135,45,141,574,{size:15.0,dy:19.4,mark:[133,134],expect:'self.link_snr_db >= thr'});
  sub('端口独立估计信噪比',631,104,285);
  body('用反向帧前导码估计信噪比，\n新样本权重为 0.3。按速率从高\n到低查表，在帧成功率为 95%\n的标定门限上再留 1 dB。',631,146,287,16.5,INK,28);
  const examples=hops.filter(t=>t.seed===315);
  const show=h=>Object.keys(h.modes)[0].replace('+H',' + H');
  const comp=examples.find(t=>!t.adaptive);
  const configs=[comp,...examples.filter(t=>t.adaptive)];
  assert.equal(new Set(examples.filter(t=>!t.adaptive).map(t=>t.forward_samples)).size,1);
  sub('同一份 PUT 请求的两跳记录',45,285,442);
  tx('种子 315　20 个数据段　H = Hamming(7,4)',504,285,410,28,14.8,{align:'right',col:MUTE});
  table([['策略','两跳噪声 σ','H1 → SW','SW → H4','两跳采样点总数'],
    ...configs.map(r=>[r.adaptive?'逐跳选档':'固定调制编码',r.adaptive?r.sigma.map(v=>f(v,1)).join(' / '):'两种排列',
      show(r.H1),show(r['SW.p3']),num(r.forward_samples)])],
    45,320,[136,154,188,188,204],32,{hi:[2,3],size:15.8,head:14.9});
  tx(`两种噪声排列各测 3 对。与固定方案相比，首次发送数据段的采样点总数降幅中位数为 ${pc(savedFraction)}。`,
    46,457,870,30,15.9,{col:TEAL,bold:true});
  note(brief?24:48,`用同一份文件，我们把两跳噪声互换。交换机按出口重新选档，低噪声一跳用 16QAM，另一跳用带汉明码的 BPSK。与两跳固定使用后者相比，六组配对的首发采样点降幅中位数为 ${pc(savedFraction)}。`,
    '对照表格最后两行。观察噪声交换后，两个出口的调制方式也交换了位置。',
    '用 141 B 的 MAC 帧标定选档门限。补充实验只改变 H1 与 SW、SW 与 H4 两条双向链路的噪声配置。每种排列用种子 315、316、317 各比较一次固定和自适应方案。全部 12 次都核对了两跳的 MAC 帧、服务器文件和回读正文。统计两个出口每个 PUT 序号首次发送的完整波形，含前导码、PHY 头和空闲，不含控制帧、重传或 GET。表内总数为种子 315，降幅为六对中位数。这个指标衡量采样开销，不能直接推算端到端耗时。');
}

function adaptive(){
  page('调制编码选择与传输用时',
    'results/adaptive.json。用 141 B MAC 帧标定 95% 成功率门限。按反向前导码估计信噪比，选档留 1 dB 余量。');
  const cell=v=>v.phase==='complete'?f(v.time)+' s':(v.phase==='connect'?'建连超时':'数据超时');
  const schemes=['固定 BPSK','固定 BPSK+H','固定 16QAM','自适应'];
  const adRows=[.1,.3,.6,.9].map(n=>schemes.map(k=>A.transfer.find(r=>r.scheme===k&&r.noise===n)));
  table([['噪声 σ','BPSK','BPSK + Hamming','16QAM','自适应','H1 主要档位'],
    ...adRows.map(rs=>[f(rs[0].noise,1),...rs.map(cell),
      Object.entries(rs[3].mcs_used).sort((a,b)=>b[1]-a[1])[0][0].replace('QAM16','16QAM').replace('BPSK+H','BPSK + Hamming')])],
    45,114,[104,125,197,131,121,192],39,{size:16,accent:[4]});
  caption('传输 20,000 B。表内为数据阶段用时。σ = 0.1 时取三轮中位数，其余各测一次。',46,314,864,14.5);
  sub('发送采样与实际耗时（σ = 0.1）',46,367,425);
  body(`相比固定 BPSK，H1 的采样点数减少 ${pc(A.median_sample_saving)}。\n固定 BPSK 用时为自适应的 ${f(A.median_speedup)} 倍。`,46,405,454,16.5);
  sub('固定方案的失效条件',531,367,381);
  body(`16QAM 在三档噪声下未完成传输。\n建连限时 ${A.connect_timeout} s，数据限时 ${A.data_timeout} s。`,531,405,388,16.5);
  note(33,'这里换成两跳噪声相同的二万字节实验。采样点只计 H1 发出的波形，计入控制帧。程序耗时还包括调制解调、线程调度与等待。低噪声下逐轮计算配对比值后再取中位数。各档噪声下自适应均能完成传输，固定 16QAM 则有两次未能建连。高噪声下自适应选择了更稳健的低阶调制和编码。','python -X utf8 demos/demo_level3.py adaptive',
    `σ = 0.9 时，H1 的 ${sum(Object.values(adRows[3][3].mcs_used))} 次发送使用 BPSK 加 Hamming，记录 ${adRows[3][3].retx} 次重传。采样数包含握手等控制帧。门限用 22 档、6 种设置、每档每设置 120 帧标定。`);
}

function lossRecovery(){
  page('数据丢失与确认丢失的恢复',
    'slides/evidence.json 的 gap 和 last_ack 分别在 H1 与 H4 的发送线路上丢弃一个指定帧。另附 recordings/logs/L3.log 第 9–14、63–65 行的带噪多段传输。');
  sub('首段丢失　H1 → H4',45,105,425);
  table([['到达序号','乱序缓存','累计确认号','已交付'],
    ...gap.arrivals.map(r=>[r.seq,r.ooo.length?r.ooo.join('、'):'空',r.next,r.pending])],
    45,144,[94,105,114,90],30.5,{left:[],size:15.5,head:14.1,hi:[3]});
  caption('缺口触发 NAK 0。补回第 0 段后按序交付。',46,271,424,14.1);
  sub('末次 ACK 丢失　H4 → H1',493,105,426);
  body('H4 已交付完整消息，首次确认在回程丢失。\nH1 超时后以原序号重传，H4 只补发确认。\n发送端等所有数据获确认后才发 FIN。',493,142,423,16.2,INK,26);
  table([['同一段到达','重传次数','应用交付'],[last_ack.arrivals.length,last_ack.retx,last_ack.delivered]],
    493,231,[151,131,140],31.5,{left:[],size:15.9,head:14.6,hi:[1]});
  const tally=rawLines('confirmed').match(/已确认数据段 (\d+)\/(\d+)，重传 (\d+) 次/);
  assert.ok(tally && tally[1]===tally[2]);
  const byNak=Number(rawLines('confirmed').match(/'retx_NAK': (\d+)/)[1]);
  const byTime=Number(rawLines('confirmed').match(/'retx_超时': (\d+)/)[1]);
  assert.equal(byNak+byTime,Number(tally[3]));
  tx(`带噪传输　6,000 B，${tally[1]}/${tally[2]} 段已确认`,45,309,493,27,16.3,{col:TEAL,bold:true});
  tx(`NAK 触发 ${byNak} 次，超时触发 ${byTime} 次，共重传 ${tally[3]} 次`,475,309,440,27,15.4,{align:'right',col:MUTE});
  picture('retx.png',45,344,870,'检测到序号缺口，向 H1 发送 NAK。另一段因超时重传。');
  note(42,'为了验证链路上真正发生丢失时的处理，我们分别丢掉第一个数据段和最后一份确认。第一组里，一号和二号段先到，接收端只要求补零号段。补齐后累计确认号从零跳到三。第二组里消息已经到达，发送端却没有收到确认。它重发原段，接收方按序号去重，只向应用交付一次。',
    '下方是另一轮 6,000 B 传输，σ = 0.7，每条线路另有 10% 的整帧丢弃概率。注意日志中的 NAK 和超时两种触发方式。',
    'ACK 的 seq 字段单独确认已收段，ack 字段给出下一个缺口。连接调用 close 后不再接纳新消息，先排空未确认数据，再发送 FIN，两步共享同一时限。这里只验证连接内的去重，应用若重新提交独立请求仍可能重复执行。');
}

function dispatchTimer(){
  page('发送队列中的误重传',
    'slides/timer_comparison.json。H1 上两条连接共享一个发送线程，无噪声。netsim/transport.py 的 _begin_tx 在 _tx_loop 中调用 MAC 前执行。',brief?'传输控制':null);
  sub('同一发送线程上的两条连接',45,104,494);
  const xs=[132,238,344,450];
  ['入队','50 ms','100 ms','交给 MAC'].forEach((t,i)=>{
    centered(t,xs[i]-54,149,108,24,15,{col:MUTE});
    ln(xs[i],176,xs[i],315,FAINT,1.12,false,true);
  });
  [197,275].forEach((y,i)=>{
    tx(i?'修复后':'原实现',46,y-15,79,29,16.5,{bold:true,col:i?TEAL:ORG});
    ln(xs[0],y,525,y,i?TEAL:ORG,1.85,true);
    for(const [j,x] of xs.entries()){
      if(j===0||j===3||(!i&&j===1))rect(x-4,y-4,8,8,j===3?(i?TEAL:MUTE):i?MUTE:ORG,undefined,true);
    }
  });
  tx('开始计时',105,203,105,27,14.8,{col:ORG,bold:true});
  tx('首次超时，数据仍在队列中',222,203,290,27,14.8,{col:ORG});
  centered('等待发送线程',150,245,274,25,15.2,{col:MUTE});
  centered('开始计时',393,283,113,25,15.4,{col:TEAL,bold:true});
  sub('无噪声对照　600 B',559,104,357);
  table([['计时起点','确认段数','重传次数'],
    ['入队',before.acked,before.retx],['交给 MAC',after.acked,after.retx??0]],559,145,[136,110,110],34,
    {hi:[2],warm:[1],size:16,head:14.9});
  body(`第一条连接占用线程约 ${timer.setup.hold_ms} ms。\n第二条连接的初始 RTO 为 ${timer.setup.initial_rto_ms} ms。`,559,263,356,16.1,INK,25);
  ln(45,329,915,329,FAINT,1);
  tx('netsim/transport.py     Connection._begin_tx',45,339,507,28,16,{face:MONO,bold:true,col:TEAL});
  tx('出队时重新核对段号，跳过已确认的重传。',515,340,400,27,15.4,{align:'right',col:MUTE});
  code('netsim/transport.py',142,145,45,378,870,{size:16.6,dy:21.1,mark:[145],expect:'entry.sent_at = time.monotonic()'});
  note(brief?21:39,`无噪声时，一条连接占用发送线程 ${timer.setup.hold_ms} 毫秒，另一条排队 ${timer.setup.initial_rto_ms} 毫秒就超时了。改为交给 MAC 时才计时，出队再查确认状态，同样六段数据，重传从 ${before.retx} 次降到 ${after.retx??0} 次。`,'',
    '这是一次受控的修复前后对照。连接先把段分配到窗口，但仍可能在主机发送队列中等待。第 142–144 行检查段是否仍在未确认集合中，第 145 行记录实际提交时刻。只采样未重传段估计 RTT，RTO 参考 RFC 6298 的平滑方法。该改动只消除这类排队误判。');
}

function windowAndFlow(){
  page('发送窗口与接收端流量控制',
    'results/transport.json 的 window_trials，netsim/transport.py 的 Connection.recv。下图按 recordings/logs/L3.log 第 78–121 行的 8 条消息演示逐步回放。');
  sub('窗口扫描　有效速率（kb/s）',45,103,408);
  graph('bar',38,140,405,141,T.window.map(r=>r.window),[['速率中位数',T.window.map(r=>r.goodput/1e3)]],
    {min:0,max:150,step:50,labels:true,format:'0.0',size:12.5,colors:T.window.map(r=>r.window===16?TEAL:'79AAA6'),
      alt:'发送窗口从 1 段增至 16 段，有效速率从 14.14 提高到 116.96 kb/s，32 段为 117.26 kb/s。'});
  centered('发送窗口（段）',41,278,400,25,14.4,{col:MUTE});
  caption('每次发送 8,000 B，每跳增加 10 ms，取三轮中位数。',45,302,422,14.1);
  tx('netsim/transport.py    Connection.recv',471,104,450,25,15.6,{face:MONO,col:TEAL,bold:true});
  code('netsim/transport.py',257,262,471,139,444,{size:15.1,dy:18.8,mark:[259,262],expect:'self.unread_segs -= n'});
  body('窗口降至零时暂停发送新段。应用读走消息后\n主动通告余量，发送端也可用 PROBE 查询。',471,274,448,15.9,INK,25);
  const hits=rawLines('flow').match(/窗口探测 (\d+) 次/);
  assert.ok(hits && rawLines('flow').includes('已确认 8/8'));
  picture('window.gif',46,348,641,'真实日志回放。对端窗口归零，应用读走消息，接收端主动通告余量，最终确认 8/8 段。');
  sub('慢接收端实录',711,349,204,TEAL,16.6);
  body(`接收缓冲 4 段\n每 0.3 s 读取一条\n探测 ${hits[1]} 次，确认 8/8`,711,388,210,15.4,INK,26);
  note(brief?30:41,`把发送窗口从一段增至十六段，有效速率提高到原来的 ${gain} 倍。再加到三十二段，变化已经很小。现在看现场传输，缺段由 NAK 或超时触发重传。让接收端慢下来，窗口归零。应用读走一条后，接收端主动通告空位，发送恢复。`,
    '从项目根目录运行 '+run3+'。第一次暂停时核对 6,000 B 数据的摘要和 53/53 段确认。回车进入流控，看 8 条消息按序收齐。',
    `发送窗口受配置值与对端通告窗口中较小者限制。左图为 8,000 B 传输，窗口 16 与 32 的三轮测量范围重叠。下图来自 4 段缓冲的 8 条消息演示，探测数会随调度变化。正式流控实验用 8 段缓冲，${T.flow_stats.acked} 段全部确认，共探测 ${T.flow_stats.probe} 次。探测不占用数据段序号，也不计入重传。`);
}

function codingTradeoff(){
  page('汉明码的纠错收益与重传代价',
    'results/coding.json 中的单链路实验与 results/transport.json 的 12,000 B 传输。下方为 recordings/logs/L3.log 第 129–130 行的两跳演示。');
  sub('单链路有效速率（kb/s）',45,102,485);
  graph('line',35,141,493,190,C.frame.map(r=>f(r.noise,1)),[
    ['无编码',C.frame.map(r=>r.goodput_uncoded/1000)],['Hamming(7,4)',C.frame.map(r=>r.goodput_coded/1000)]],
    {max:60,step:15,colors:[ORG,TEAL],size:13.3,alt:'从噪声标准差 0.8 这一测量点开始，编码组的有效速率超过未编码组，极高噪声下两者均趋于零。'});
  centered('噪声标准差 σ',40,330,487,28,15,{col:MUTE});
  caption(`σ = 0.9 时，150 帧中通过校验的帧数由 ${ff.success_uncoded} 增至 ${ff.success_coded}。`,45,356,484,14.7);
  const records=T.noise.filter(r=>[.6,.8].includes(r.noise));
  sub('两跳可靠传输　12,000 B',541,102,377);
  table([['噪声 σ','编码','重传次数','交付用时'],
    ...records.map(r=>[f(r.noise,1),r.coding?'汉明码':'无',r.retx,f(r.time,3)+' s'])],
    541,147,[78,87,96,113],30.4,{size:15.2,head:14.5,hi:[4],warm:[3],left:[]});
  body(`σ = 0.6 时，编码增加了交付用时。\nσ = 0.8 时，重传由 ${r8(false).retx} 次降至 ${r8(true).retx} 次，\n交付用时从 ${f(r8(false).time)} s 降至 ${f(r8(true).time)} s。`,541,310,381,15.6,INK,24);
  tx('两跳演示',45,393,121,28,16.3,{bold:true,col:TEAL});
  tx('H1 → 交换机 → H2　　σ = 0.9　　每组 30 条消息，关闭重传',165,393,749,28,15.5,{col:MUTE});
  picture('coding.png',45,430,870,'星型网录屏日志。关闭重传，无编码交付 0/30，编码交付 30/30。');
  note(brief?20:39,`在低噪声下，编码冗余增加了传输时间。把噪声提高到零点八，同样一万二千字节，重传从 ${r8(false).retx} 次降到 ${r8(true).retx} 次。现场关闭重传，直接比较两组各三十条消息的交付数。`,
    '在终端按回车，读出本次两组交付数量。图表与日志分别对应单链路、两跳可靠传输和关闭重传的两跳演示。',
    `左图每档各发 150 帧。σ = 0.9 时，单链路有效速率从 ${kb(ff.goodput_uncoded)} 增至 ${kb(ff.goodput_coded)} kb/s。另测 20 万信息位，译码纠正 ${bf.corrected_info} 个原错，新增 ${bf.introduced_info} 个错误，误比特率净降 ${pc(bf.net_reduction,2)}。右表两跳传输每次 105 段。录屏两组交付 0/30 和 30/30，独立复跑中也观察到 28/30。多线程会改变噪声样本的使用顺序。`);
}

function wireless(){
  const wk=['Rayleigh 1 rx','Rayleigh 2 rx MRC','Rayleigh 4 rx MRC','2x2 SVD'];
  const names=['单支路','两支路 MRC','四支路 MRC','2×2 单流 SVD'];
  const trials=wk.map(k=>W.frame_trials.find(r=>r.scheme===k&&r.noise===.5));
  const transport=wk.map(k=>W.transport[k]);
  page('无线接收分集与两跳丢帧',
    'results/wireless_net.json。H1 经交换机向 H3 单播，H2 检查非目标过滤。两跳均模拟瑞利衰落。');
  sub('两跳帧传输（σ = 0.5）',45,112,565);
  tx('可靠传输（σ = 0.4）',687,114,228,26,16,{bold:true,align:'center',col:ORG});
  table([['信道配置','上行失败','下行失败','交付帧数','交付率','数据段重传次数'],
    ...trials.map((r,i)=>[names[i],r.uplink_bad,r.downlink_bad,r.verified,pc(r.delivery),transport[i].retx])],
    45,155,[187,117,117,126,121,202],35,{size:16,head:15,accent:[4]});
  caption('每组发 150 帧，每帧载荷 128 B。最右列为独立传输 20,000 B 时的重传次数。',46,337,866);
  sub('逐跳损失分解',45,383,400);
  body(`上行丢失 ${trials[0].uplink_bad} 帧。到达交换机的 ${trials[0].frames-trials[0].uplink_bad} 帧中，\n另有 ${trials[0].downlink_bad} 帧在下行失败，H3 最终收到 ${trials[0].verified} 帧。`,45,417,431,16.5);
  sub('20,000 B 可靠传输',493,383,419);
  body(`四种配置均已确认 ${transport[0].acked} 个数据段。\n单支路重传 ${transport[0].retx} 次，两支路 MRC 重传 ${transport[1].retx} 次。`,493,417,417,16.5);
  note(32,`单支路的 ${trials[0].frames} 帧中，上行失败 ${trials[0].uplink_bad} 帧，下行又失败 ${trials[0].downlink_bad} 帧，最终交付 ${trials[0].verified} 帧。四支路合并交付了 ${trials[2].verified} 帧，双天线单流 SVD 交付了 ${trials[3].verified} 帧。`,
    'python -X utf8 demos/demo_level3.py wireless',
    'MRC 通过前导码估计各支路的有符号增益，加权合并后解调。2×2 单流 SVD 假设收发双方已知信道矩阵，使用最大奇异值对应的收发向量。每个分支都由课程 Cable 加噪。σ = 0.4 的四次可靠传输各验证 20,000 B。不能由一个噪声点的 150 帧推断永不出错。');
}

function fileIntegrity(){
  page('MFTP 上传与回读校验',
    'demos/demo_level3.py 与 recordings/logs/L3.log 第 175–184 行。slides/evidence.json 另存落盘和回读的完整 SHA-256。');
  tx('demos/demo_level3.py     demo_app',46,103,500,28,16.3,{face:MONO,bold:true,col:TEAL});
  code('demos/demo_level3.py',151,155,45,136,870,{size:16.1,dy:20,mark:[154],expect:'cli.get("report.txt").body != report'});
  picture('file.png',45,261,870,'PUT 返回 201，GET 返回 1,980 B，并核对摘要。HEAD 只返回文件元数据。');

  tx('H1  →  SW  →  H4      端口 21      σ = 0.5',522,104,392,25,15.4,{col:MUTE,align:'right'});
  note(brief?22:34,`现在用 MFTP 上传文件。H4 返回 201，第 154 行又读回 ${num(file.body_bytes)} 字节，逐字节比较。另一次实验直接读取服务器文件，三份摘要也一致。`,
    '回车进入文件服务，先显示目录和 5,000 B 下载校验。再次回车查看 PUT、GET 和 HEAD。核对摘要前缀 '+sha+'，结束后按回车退出。',
    '屏幕为实录中 σ = 0.5 的演示。报文先按 Content-Length 核对长度，再比较 SHA-256。另在重放脚本中直接核验服务器磁盘文件。异构链路的补充实验复用了同一份文件，噪声配置不同。');
}

function findings(){
  page('主要实验结果与局限',
    '分片与文件回读见 slides/evidence.json。并发、编码与传输对照来自 results/concurrency.json、results/transport.json、slides/timer_comparison.json。逐跳选档补充实验见 slides/hop_trace.json。');
  const rows=[
    ['Level 1','点对点通信','同号消息混片，重组后再做整体校验','逐帧校验通过，整体校验拒绝混片'],
    ['Level 2','多主机交换','四台主机同时发送，每台 20 条',`独立收发 ${sw4(true).verified}/80 条，单访问 ${sw4(false).verified}/80 条`],
    ['Level 3','可靠传输','重传计时起点从入队移至提交 MAC',`无噪声排队试验中，重传由 ${before.retx} 次降至 ${after.retx??0} 次`],
    ['Level 4','信道编码','σ = 0.8，传输 12,000 B，加入汉明码',`重传由 ${r8(false).retx} 次降至 ${r8(true).retx} 次`],
    ['Level 5','文件服务',`上传 ${num(file.body_bytes)} B 文件，落盘后回读`,'原文件、服务器副本、回读内容一致'],
    ['拓展实验','逐跳选档','对调两跳噪声，比较 6 对传输',`首发数据段采样点总数降幅中位数 ${pc(savedFraction)}`],
  ];
  table([['章节','功能','实验条件与处理方法','观察结果'],...rows],
    45,109,[105,127,315,323],36.1,{size:15.0,head:15.2,left:[0,1,2,3],accent:[0]});
  sub('验证范围',45,377,300);
  body(`单机仿真中，${TEST.passed.length} 项回归测试通过。四组传输对照共 ${ackRuns.length+A.trials.filter(r=>r.phase!=='complete').length} 次，${ackRuns.length} 次成功，${num(sum(ackRuns.map(r=>r.acked)))} 个新发段全部获确认。\n固定方案有 4 次超时。逐跳选档依赖信道近似互易，采样点降幅不能直接换算为端到端用时降幅。`,45,409,871,15.5,INK,26);
  tx('附录',46,479,56,28,14.2,{bold:true,col:MUTE,name:'附录目录'});
  tx('回归测试',110,479,98,28,14.2,{col:TEAL,link:core+1,name:'附录链接'});
  tx('资料与复现',222,479,135,28,14.2,{col:TEAL,link:core+2,name:'附录链接'});
  note(brief?16:29,'文件上传与回读一致。调整计时起点消除了这组试验的误重传。逐跳选档减少了采样点，程序耗时还受调度影响。谢谢各位老师。',
    '正文结束。单击左下角可以打开回归测试和参考资料，右上角可返回目录。',
    '59 次为窗口、噪声与编码、无线网络和自适应对照中的成功传输。另有固定方案的四次失败，其中两次建连超时，两次数据阶段超时。补充对照使用相同的 MFTP 请求进行 12 次上传和回读，与原报告统计分开。');
}

function checks(){
  page('回归测试范围',
    'results/tests.json 中的测试清单，按主要验证目标分类。每个函数只计一次。');
  const suites=[
    ['物理层与信道编码','字符串、非整字节、同步、噪声、五种调制、单错纠正',[
      'crc', 'hamming_corrects_single_errors',
      'coding_counts_same_data_positions', 'string_bits_roundtrip',
      'phy_all_modulations', 'phy_noise_only_is_rejected',
      'bitstream_exact_length', 'sync_large_offset_and_preamble_in_payload']],
    ['分片与完整性','帧损坏、长度上限、乱序、重复片、同号混片',[
      'mac_crc_detects_corruption', 'fragment_reassembly_out_of_order',
      'p2p_long_message', 'reassembler_rejects_mixed_messages',
      'duplicate_fragment', 'fragment_boundaries']],
    ['网络与拓扑','目标过滤、级联、防环、回环、地址唯一性、波形路径',[
      'star_unicast_and_filtering', 'two_switch',
      'loopback_and_invalid_dst', 'stp_breaks_loop',
      'unique_device_addresses_and_names', 'interhost_signal_path']],
    ['窗口与重传','初始窗口、探测、端口耗尽、队列等待、发送超时',[
      'reliable_transport_with_loss', 'rst_and_port_exhaustion',
      'zero_window_probe_not_counted_as_retx', 'initial_peer_window',
      'cancel_unsent_message', 'queued_data_does_not_time_out_before_dispatch',
      'partial_send_aborts_connection']],
    ['连接关闭与统计','末段或确认丢失、关闭时限、零窗口、停机与计数快照',[
      'stop_reaps_workers_and_unblocks_waiters', 'close_last_data_loss_retries_before_fin',
      'close_lost_ack_no_duplicate_delivery', 'close_continuous_loss_one_deadline_and_abort',
      'close_fin_ack_timeout_is_distinct', 'close_retry_exhaustion_is_not_success',
      'close_no_success_on_concurrent_stop', 'confirmed_stats_wait_for_last_ack',
      'close_drains_queued_segments_at_zero_window', 'close_default_recovers_last_frame_in_one_call',
      'demo_reports_confirmed_segments']],
    ['无线与自适应','调制编码选择、接收分集、SVD 波束成形',[
      'adaptive_mcs', 'wireless_diversity_in_network',
      'mimo_svd_phy_and_star']],
    ['文件服务','上传与回读、报文长度和摘要校验',[
      'mftp', 'message_integrity_check']]
  ];
  assert.deepEqual(suites.flatMap(r=>r[2].map(k=>'test_'+k)).sort(),[...TEST.passed].sort());
  table([['测试类别','主要检查项','通过数'],
    ...suites.map(([name,desc,items])=>[name,desc,items.length])],
    45,118,[205,551,114],37,{size:15.8,head:15,left:[0,1],accent:[2]});
  tx(`合计通过 ${TEST.passed.length} 项，失败 ${TEST.failed.length} 项。`,46,431,470,37,18,{bold:true,col:TEAL});
  tx(`Python ${TEST.python}    NumPy ${TEST.numpy}    ${TEST.system}`,525,432,390,35,15,{align:'right',col:MUTE});
  note(0,'表中按测试函数计数。实验曲线中的重复试验和额外重放没有计入回归测试总数。','',
    '测试覆盖已列条件。检查原始实验记录可单独运行 tests/check_results.py。');
}

function references(){
  page('参考资料与实验复现',
    'ASSIGNMENT.md、README.md 与课程报告第 2–5 节。各项命令从项目根目录执行。');
  sub('参考文献',45,113,460);
  const references=[
    ['信道容量　C. E. Shannon (1948)','A Mathematical Theory of Communication.','Bell System Technical Journal 27, Theorem 17.'],
    ['单错纠正　R. W. Hamming (1950)','Error Detecting and Error Correcting Codes.','Bell System Technical Journal 29, 147–160.'],
    ['重传定时　V. Paxson et al. (2011)','Computing TCP’s Retransmission Timer.','IETF RFC 6298, §§ 2–3.'],
    ['无线链路　D. Tse & P. Viswanath (2005)','Fundamentals of Wireless Communication.','Cambridge University Press, Chapter 8.']
  ];
  references.forEach(([t,a,b],i)=>{
    const y=160+i*80;
    tx(t,46,y,459,23,15.2,{bold:true});
    tx(a,46,y+24,460,21,15,{face:SER,col:MUTE});
    tx(b,46,y+44,460,20,14.5,{face:SER,col:MUTE});
  });
  sub('复现命令',546,113,370);
  const commands=[['回归测试','python -X utf8 tests/run_tests.py'],['实验结果核对','python -X utf8 tests/check_results.py'],
    ['波形、分片与端到端校验','python -X utf8 slides/capture_evidence.py'],['异构链路补充对照','python -X utf8 slides/capture_hops.py']];
  commands.forEach(([t,c],i)=>{
    const y=159+i*70;
    tx(t,547,y,371,24,15.5,{bold:true,col:TEAL});
    tx(c,547,y+29,371,27,14,{face:MONO});
  });
  caption(`${TEST.system}    Python ${TEST.python}    NumPy ${TEST.numpy}`,547,444,371,14);
  note(0,'原始实验记录保存在 results 目录。演示补充实验另存于 slides/hop_trace.json。涉及多线程的计时会随机器负载和调度变化。','',
    '参考链接\nhttps://web.mit.edu/6.441/spring05/reading/shannon1948.pdf\nhttps://doi.org/10.1002/j.1538-7305.1950.tb00463.x\nhttps://www.rfc-editor.org/rfc/rfc6298.html\nhttps://www.cambridge.org/core/books/abs/fundamentals-of-wireless-communication/mimo-ii-capacity-and-multiplexing-architectures/F4A341B69A511E5DF835B5AFA28CDF1B\n项目使用自定义协议，定时器借鉴平滑 RTT 和偏差估计。');
}

// 使用 PowerPoint 原生视频对象，单击播放、全屏显示、结束回到本页。
// 形状编号在图表和普通形状统一编号之后获取，避免指向错误的媒体对象。
async function embedRecording(xml){
  if(!film)return;
  xml.file('ppt/media/EE315_VSCode_Core.mp4',film,{compression:'STORE'});
  xml.file('ppt/media/play.png',fs.readFileSync(path.join(mediaDir,'play.png')));
  for(const [build,{label,start,stop}] of clips){
    const no=program.indexOf(build)+1;
    assert.ok(no>0 && start>=0 && stop>start && stop<=movieLength);
    const slide=xml.file('ppt/slides/slide'+no+'.xml');
    const rel=xml.file('ppt/slides/_rels/slide'+no+'.xml.rels');
    const doc=await slide.async('string'),original=await rel.async('string');
    assert.ok(!doc.includes('<p:timing') && doc.includes('</p:spTree>'));
    const next=(source,re)=>Math.max(0,...Array.from(source.matchAll(re),v=>Number(v[1])))+1;
    const shape=next(doc,/<p:cNvPr id="(\d+)"/g);
    const k=next(original,/Id="rId(\d+)"/g);
    const std='http://schemas.openxmlformats.org/officeDocument/2006/relationships/';
    const media='http://schemas.microsoft.com/office/2007/relationships/media';
    const links=[[std+'video','EE315_VSCode_Core.mp4'],[media,'EE315_VSCode_Core.mp4'],[std+'image','play.png']]
      .map(([type,file],i)=>`<Relationship Id="rId${k+i}" Type="${type}" Target="../media/${file}"/>`).join('');
    xml.file(rel.name,original.replace('</Relationships>',links+'</Relationships>'));
    const pic=[
      '<p:pic><p:nvPicPr>',
      `<p:cNvPr id="${shape}" name="VS Code · ${label}录屏" descr="单击全屏播放${label}章节">`,
      '<a:hlinkClick r:id="" action="ppaction://media"/></p:cNvPr>',
      '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>',
      `<p:nvPr><a:videoFile r:link="rId${k}"/><p:extLst><p:ext uri="{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}">`,
      `<p14:media xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" r:embed="rId${k+1}">`,
      `<p14:trim st="${start}" end="${movieLength-stop}"/>`,
      '</p14:media></p:ext></p:extLst></p:nvPr></p:nvPicPr>',
      `<p:blipFill><a:blip r:embed="rId${k+2}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>`,
      `<p:spPr><a:xfrm><a:off x="${867*12700}" y="${37*12700}"/><a:ext cx="${48*12700}" cy="${27*12700}"/></a:xfrm>`,
      '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>',
    ].join('');
    const timing=[
      '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">',
      '<p:childTnLst><p:video fullScrn="1"><p:cMediaNode vol="80000">',
      '<p:cTn id="2" fill="remove" display="0"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst></p:cTn>',
      `<p:tgtEl><p:spTgt spid="${shape}"/></p:tgtEl></p:cMediaNode></p:video>`,
      '</p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>',
    ].join('');
    xml.file(slide.name,doc.replace('</p:spTree>',pic+'</p:spTree>').replace('</p:sld>',timing+'</p:sld>'));
  }
}

async function main(){
  // 校标直接复用课程报告模板。裁剪框隐藏透明留边，原始 PNG 保留在文稿中。
  const template=await Zip.loadAsync(fs.readFileSync(path.join(ROOT,'report','template.docx')));
  const logo=await template.file('word/media/image1.png').async('base64');
  for(const build of talk) build(logo);
  assert.equal(idx,core+appendix);
  assert.equal(sum(speaker.map(r=>r.seconds)),brief?270:600);
  assert.equal(idx,speaker.length);
  const xml=await Zip.loadAsync(await P.write({outputType:'nodebuffer'}));
  // 只带完整版上台时，也可从 PowerPoint“自定义放映”进入课堂路线。
  // 用 presentation.xml 中的关系编号引用原页，无需复制页面或改变默认顺序。
  if(!brief){
    const pres=xml.file('ppt/presentation.xml');
    const doc=await pres.async('string');
    const rels=Array.from(doc.matchAll(/<p:sldId\b[^>]*r:id="([^"]+)"/g),m=>m[1]);
    assert.equal(rels.length,core+appendix);
    const slides=shortTalk.map(build=>{
      const n=fullTalk.indexOf(build);
      assert.ok(n>=0 && n<core);
      return `<p:sld r:id="${rels[n]}"/>`;
    }).join('');
    const show=`<p:custShowLst><p:custShow name="五分钟课堂展示" id="1"><p:sldLst>${slides}</p:sldLst></p:custShow></p:custShowLst>`;
    assert.ok(doc.includes('<p:defaultTextStyle>'));
    xml.file(pres.name,doc.replace('<p:defaultTextStyle>',show+'<p:defaultTextStyle>'));
  }
  const first=xml.file('ppt/slides/slide1.xml');
  const slide1=await first.async('string');
  const pic=slide1.replace(/(<p:blipFill>[\s\S]*?<\/a:blip>|<p:blipFill><a:blip [^>]+?\/>)\s*(?:<a:srcRect[^>]*\/>)?<a:stretch>/,
    '$1<a:srcRect l="24900" t="40940" r="24810" b="40840"/><a:stretch>');
  assert.ok(pic!==slide1,'未找到校标图片，请使用 pptxgenjs 3.12.0');
  xml.file(first.name,pic);
  for(const [no,[l,t,r,b]] of cropRects){
    const slide=xml.file('ppt/slides/slide'+no+'.xml');
    const original=await slide.async('string');
    const clipped=original.replace(/(<p:blipFill>[\s\S]*?<\/a:blip>|<p:blipFill><a:blip [^>]+?\/>)\s*(?:<a:srcRect[^>]*\/>)?<a:stretch>/,
      `$1<a:srcRect l="${l}" t="${t}" r="${r}" b="${b}"/><a:stretch>`);
    assert.notEqual(original,clipped,'未找到 VS Code 原图');
    xml.file(slide.name,clipped);
  }
  // 图表、表格与文本框在同一页时，库有时给它们分配同一形状编号。
  // 链接只保留在形状层，整块文字均可点击，避免文字和形状重复注册。
  for(const slide of xml.file(/^ppt\/slides\/slide\d+\.xml$/)){
    let nextId=1;
    const body=(await slide.async('string'))
      .replace(/<p:cNvPr id="\d+"/g,()=>'<p:cNvPr id="'+nextId+++'"')
      .replace(/<a:hlinkClick [^>]*? action="ppaction:\/\/hlinksldjump" tooltip="[^"]*">[\s\S]*?<\/a:hlinkClick>/g,'');
    // 保留目录的链接提示，正文的章节编号使用普通标题字形。
    const styled=body.replace(/<p:sp>[\s\S]*?<\/p:sp>/g,shape=>
      shape.includes('-分章"')?shape.replace(/ u="sng"/g,' u="none"'):shape);
    xml.file(slide.name,styled);
  }
  // pptxgenjs 3.12 在散点图中将刻度标签固定在过零轴，负值会让文字压到数据线上。
  for (const chart of xml.file(/^ppt\/charts\/chart\d+\.xml$/)){
    let doc=await chart.async('string');
    if(doc.includes('<c:scatterChart>')){
      doc=doc.replace(/<c:valAx>[\s\S]*?<\/c:valAx>/g,
        ax=>ax.replace(/<c:tickLblPos val="[^"]+"\/>/,'<c:tickLblPos val="low"/>')
             .replace(/<c:(?:crossesAt|crosses) val="[^"]+"\/>/,'<c:crosses val="min"/>'));
      xml.file(chart.name,doc);
    }
  }
  // pptxgenjs 3.12 可能把折线图的实测 0 写成空格，缓存中则保留 0。
  // 只在相应原始数据确为 0 时回填，使 PowerPoint 的“编辑数据”与图中读数一致。
  for(const [i,columns] of chartData.entries()){
    const embedded=xml.file('ppt/embeddings/Microsoft_Excel_Worksheet'+(i+1)+'.xlsx');
    const book=await Zip.loadAsync(await embedded.async('nodebuffer'));
    const sheet=book.file('xl/worksheets/sheet1.xml');
    const fixed=(await sheet.async('string')).replace(/<c r="([A-Z])(\d+)"><v><\/v><\/c>/g,
      (cell,col,row)=>{
        assert.ok(columns[col.charCodeAt(0)-65][Number(row)-2]===0,'意外的图表空值');
        return cell.replace('<v></v>','<v>0</v>');
      }).replace('<sheetData>','<cols><col min="1" max="'+columns.length+'" width="23" customWidth="1"/></cols><sheetData>');
    book.file(sheet.name,fixed);
    const tableFile=book.file('xl/tables/table1.xml');
    book.file(tableFile.name,(await tableFile.async('string')).replace(/ref="([A-Z0-9:]+)'"/,'ref="$1"'));
    xml.file(embedded.name, await book.generateAsync({type:'nodebuffer',compression:'DEFLATE'}));
  }
  await embedRecording(xml);
  const bytes=await xml.generateAsync({type:'nodebuffer',compression:'DEFLATE'});
  const out=args[0] || path.join(ROOT,brief?'EE315_Final_Project_Brief.pptx':'EE315_Final_Project_Presentation.pptx');
  fs.writeFileSync(out,bytes);
  if(args[1])fs.writeFileSync(args[1],JSON.stringify(speaker,null,2));
  console.log(`已写入 ${core} 页正文、${appendix} 页附录，主讲计时 ${sum(speaker.map(r=>r.seconds))} 秒，文件大小 ${bytes.length} B`);
}
main().catch(e=>{ console.error(e); process.exitCode=1; });
