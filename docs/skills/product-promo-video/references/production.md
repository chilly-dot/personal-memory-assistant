# 制作细节：时间轴、渲染与验收

用于实现或排查制作工程，不要求所有任务采用同一渲染库。

## 音乐与时间轴

复制 `assets/timeline-example.json` 到工程并修改 duration、music_start、fps、scenes、cues。scene/cue 时间从影片 0 秒开始；源音乐位置等于 `music_start + 影片时间`。样片音乐起点还需加 sample_start，音效分轨也按相同影片起点裁切。

命令中的 `<skill-dir>`、`<job-dir>` 和程序路径需要替换；不假定制作者的开发环境。

```text
python <skill-dir>/scripts/analyze_music.py music.mp3 --start 24.961 --duration 73.4 --output <job-dir>/music-analysis.json --ffmpeg /path/to/ffmpeg
python <skill-dir>/scripts/synthesize_sfx.py <job-dir>/timeline.json <job-dir>/sfx.wav --gain 0.8
```

分析脚本需要 NumPy 和 FFmpeg，计算所选片段的 STFT 正向频谱差，低频与宽频加权，输出相对于片段起点的瞬态候选。它不判断乐句、不估计 BPM；静音或鼓点不清晰时可以没有候选，改按听感安排。若使用拍网格，另核对拍点，不能直接把每个候选当节拍。

click 匹配按压，whoosh 支撑短镜头连接，impact 支撑少数重要成果落版。不要每条文字都配声音。音效确定性合成无需外部服务，但声音与音乐最终混合后仍需试听和峰值检查。

## 确定性画面

预览使用音频时钟，导出使用 `t = sample_start + frame_index / fps`；背景、相机、光标、输入、粒子和纹理使用同一 t。提前等待字体、图片、3D 纹理和模块加载，暴露 ready/error 状态。

配置与渲染模块分离；相机/纸张插值不依赖上一帧的累计状态。随机元素固定种子或预生成。前进、倒退 seek 后同一时刻应恢复同一画面。

模拟打字时只遮盖需变化的局部文本，再按时间绘制，不抹去无关页面结构。长行先测宽，避免叠写原有界面标题；点击坐标经过界面平面或 3D 投影映射后再画光标。

PPT 采用真实页面纹理，英雄页靠近后正面停稳；小字不承担主信息。图示拆解只表达现有逻辑，不能添加不存在的结果。多页墙完整排齐并停稳后才折叠。

## 编码与混音

Playwright 可调用以下等价接口：

```text
ready/error → timeline → seek(t)
encodeInit(fps, sample_start) → encodeChunk(first, end) → encodeFinish()
```

分批编码避免 evaluate 过久；Encoder flush 后再完成 muxer。样片起止不能超出时间轴，帧数和时长采用一致舍入，说明最多一帧的误差。探测实际浏览器编码支持，不能假定所有环境均支持 WebCodecs；必要时逐帧图像加 FFmpeg，控制临时磁盘占用。

混音示例中的数值仅为调音起点：

```text
ffmpeg -nostdin -i silent.mp4 -ss MUSIC_START -i music.mp3 -i sfx.wav -t DURATION -filter_complex "[1:a]aformat=channel_layouts=stereo,volume=0.62[m];[2:a]volume=0.95[s];[m][s]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.85:level=0:latency=1[a]" -map 0:v:0 -map "[a]" -c:v copy -c:a aac -b:a 192k -movflags +faststart output.mp4
```

按实际时长添加 afade；静音视频合适时 `-c:v copy` 避免重编码。先输出版本化成片，不覆写唯一旧成果。限幅不代替试听与实际音频测量。

## 三层验收

1. 设计：每个点击产生结果；主功能有输入到成果链；构图与镜头路径变化，成果能读完。
2. 画面：检查每镜初期、动作落点、稳定期和离场前；高运动段增加采样。看裁切、叠字、灰带、硬阴影、失焦、透视压扁、未加载素材；不能只采样中点。
3. 实际文件：全片解码，核对实际帧数/画幅/帧率/时长/音轨，截图 MP4 关键时刻并播放到结尾。源画布截图不能证明编码完整。

```text
python <skill-dir>/scripts/verify_video.py output.mp4 --ffmpeg /path/to/ffmpeg --width 1920 --height 1080 --fps 30 --duration 73.4 --frames 2202 --require-audio --output <job-dir>/verification.json
```

检查脚本用 FFmpeg 完整解码、比较所给规格并报告音频 mean/max；失败返回非零。它不判断美观或节拍，视觉和播放确认另留记录。

浏览器媒体服务应支持 byte Range：有效范围返回 206、Content-Range 和实际长度，无效范围返回 416，HEAD 不发送正文。Range 错误会使 seek 卡住，先排除服务问题。跳转后等两个绘制周期再截图；暂停 video 时 `requestVideoFrameCallback` 未必再触发，不要仅依赖它。高倍速播放 droppedFrames 不能直接证明源视频缺帧，应结合完整解码帧数。

## 可编辑工程

携带源码、分镜、时间轴、演示素材、复现命令、依赖与许可，说明音乐等未包含的素材及重新捕获界面的业务依赖。已有截图足够渲染时不启动真实后端。独立目录解包后检查素材与关键帧；不把真实账号或密钥作为复现依赖。
