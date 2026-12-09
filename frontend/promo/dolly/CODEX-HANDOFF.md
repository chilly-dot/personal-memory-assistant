# CODEX-HANDOFF · 交给 Codex 的工作交接（2026-10-03）

> 主交接文档在仓库根 [`HANDOFF.md`](../../HANDOFF.md)（项目全貌、铁律、API、全部踩坑记录）。
> 本文件聚焦：**Dolly 宣传片流水线现状 + 续作/改进指南**。先读主文档再读本文。

## 一、项目当前状态（全部已提交，git log 即进度）

```
00bb560 [docs] HANDOFF 补宣传片流水线、新坑位与提交历史
3a6a0ea [feat] 30s 产品宣传片（3 Strikes 节拍卡点）        ← 旧片（深色 Apple 风）
8f58a05 [feat] 3D 星云可见性修复
ee5348e [feat] ThreeUI 3D 背景
28cb3f1 [fix] 列举类召回 + 档案去重
8963e0c [feat] UI v6.1 精致化
4069cdb [feat] v1.1 初版存档
```

- 主应用：`localhost:8000` 可用，用户真实记忆 34 条在 `backend/data/`（**不可污染**，测试走备份还原）
- 旧宣传片（30s 深色风）：`frontend/promo/promo.html` + `personal-memory-promo.mp4`
- **新宣传片（本次交付）**：60s 自我介绍《Dolly 的一年 · 贴纸大作战》
  - 成品：`frontend/promo/dolly/dolly_v1.mp4`（60.00s · 1920×1080 · 30fps · H.264+AAC · 24MB）
  - 源码：`frontend/promo/dolly/dolly.html + dolly.js + music.js + brief.md（分镜）`
  - 中间产物：`frontend/promo/dolly-video.mp4`（无声视频）、`dolly-music.wav`（合成配乐）

## 二、新片流水线（改任何东西后如何重新出片）

时间轴引擎与旧片同构：**所有视觉状态 = f(t) 纯函数**，BPM 120（0.5s/拍 · 2s/小节 · 60s=30 小节=120 拍）。

```bash
# 1) 重新编码视频（改 dolly.js 场景后）
#    浏览器打开 http://localhost:8000/static/promo/dolly/dolly.html?encode=1&mute=1
#    控制台依次执行（每条 ≤120s）：
__encodeInit(30, 1920, 1080)
await __encodeChunk(0, 1800)      # 可分块：__encodeChunk(0,600) …
await __encodeFinish('dolly-video.mp4')   # 自动 POST /api/promo/upload 落盘

# 2) 重新合成配乐（改 music.js 音符/音色后）
await __renderAndUploadMusic('dolly-music.wav')   # OfflineAudioContext 离线渲染 → WAV 上传

# 3) 合成成片（本机 ffmpeg 在 WinGet Links）
ffmpeg -i dolly-video.mp4 -i dolly-music.wav -map 0:v -map 1:a \
  -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart dolly_v1.mp4
```

- 上传端点：`POST /api/promo/upload?name=<文件名>`（backend/main.py，仅写 frontend/promo/ 下）
- 定帧预览：`?t=<秒>` 任意时刻画面（body.render 关闭全部动画）

## 三、剧情与数据源

《贴纸大作战》：仓鼠阿记的空白手账上，Dolly 的荣誉/项目像贴纸一样噼里啪啦掉落，最后拼成完整一页人生。
所有数据来自记忆库真实条目：荣誉 11（MathorCup 国二/蓝桥杯省二/数模省二/生工国三/数据分析国一/励志+特等+一等奖学金/三好学生标兵+三好学生）、项目 3（光子实验室/国家级大创/SCI 一作）、保研东南大学、技能 3 证、志愿服务。**文案中文、名字用 Dolly、禁止出现真名/出生年月/身份证。**

## 四、已知的坑（续作必读，全部真实踩过）

1. **沙箱 fs 写文件上限 1MB**——大文件（视频/音频）必须走 `POST /api/promo/upload` 由后端落盘；MCP evaluate 返回大字符串也会被截断（按 ≤192KB 切片逐次取，base64 切片要对齐 4 字符边界）。
2. **IAB 录制 API 不可用**（304ms 截断/capture failed）——视频一律走 WebCodecs 页内编码。
3. **per-frame 栅格化**：SVG foreignObject + drawImage，页面内不能引外部图片（会污染 canvas）——角色/贴纸全部内联 SVG。`backdrop-filter` 在该管线无效（不影响交付）。
4. **场景必须做可见性门控**（dolly.js 的 SCENES 表 + `data-scn`）：否则所有元素常驻叠加成一团。
5. **apply() 会整体覆写 transform**：依赖 translate(-50%,-50%) 居中的元素会被打跑——用 left/top calc 定位（书封已修）。
6. **perl -pi 改含 `@` 的文件会吞字符**（两次踩坑）——改 HTML/JS 用 Python/Edit 工具。
7. 改后端要重启 uvicorn；改前端刷新即可；音频文件经 `?name=` 上传后落在 `frontend/promo/`（不在 dolly/ 子目录，ffmpeg 时注意相对路径）。

## 五、建议的后续任务（优先级供参考）

1. **配音旁白**：目前纯音乐；可用 TTS（如 edge-tts/云厂商）生成中文旁白轨，在 brief.md 的对应拍点插入，ffmpeg -map 2:a 混音（音量 ducking 可用 sidechaincompress）。
2. **9:16 竖屏版**：dolly.js 场景坐标全部基于 1920×1080 常量——抽出布局常量后可做 1080×1920 版本。
3. **贴纸雨密度/阿记动作细化**：STORM 数组与 hamsterPose 可扩展更多姿态（欢呼/惊讶）。
4. **主应用侧待办**（见主 HANDOFF §11）：证书图片 OCR、embedding 语义去重、pytest、9:16/导出 UI。
