# 个人记忆助手 · 动态宣传片

新版回应“静态太多、镜头变化小”的反馈，使用73.4秒的音乐段落：输入与回复逐步出现、项目资料转为简历、界面特写与成果回拉、论文原图进入汇报、PPT立体画廊/方法图特写/六页展开，再收束到品牌。

成片：`frontend/promo/personal-memory-product-film-motion-2026.mp4`，1920×1080、30fps、H.264/AAC；原60秒版独立保留。

## 修改入口

| 文件 | 内容 |
| --- | --- |
| `film.js` | 分镜、文字、界面镜头、模拟输入、简历前后对照、点击与编码 |
| `ppt-motion.js` | PPT立体页面、相机轨迹、方法图拆解与六页展开 |
| `music.json` | 实际节拍/瞬态、音乐起点和73.4秒时长 |
| `synthesize_sfx.py` | 标准库生成立体声点击/滑动/落点音效 |
| `render.cjs` | 指定片段样片、关键帧与整片导出 |
| `verify.cjs` | 在浏览器中读取成片、跳转检查、播放到结束 |
| `brief.md` / `scene-sheet.md` | 用户要求、创作取舍与分镜 |
| `assets/research-paper.png` | 实际渲染的合成论文页 |

实际界面与成果图复用`../studio-2026/assets/`；字体使用系统微软雅黑。模拟打字与逐项出现来自演示fixture，结果仍为当前项目实际简历模板和PPT渲染器输出；并非新软件功能，也不表示真实模型生成速度。

## 本地预览

在项目或可编辑包根目录：

```powershell
python -m http.server 8765 --directory frontend --bind 127.0.0.1
```

打开`http://127.0.0.1:8765/promo/studio-motion-2026/index.html`；点击播放以音频时钟驱动画面。`?t=55.5`可查看指定时刻。交互预览播放原音乐，导出成片叠加短音效。

## 样片与成片

需要Windows、Node、Python 3.10+、Edge/Chrome、FFmpeg、Playwright Core；已经提供的截图和渲染素材足够导出，不依赖业务后端与模型密钥。

```powershell
Push-Location frontend/promo/studio-motion-2026
npm install --no-save --package-lock=false playwright-core
Pop-Location
$env:FFMPEG_BIN = 'C:\工具\ffmpeg\bin\ffmpeg.exe'
$env:PYTHON_BIN = 'C:\Python311\python.exe'
# 可用 CHROME_BIN 显式选择Chrome；默认系统Edge。
node frontend/promo/studio-motion-2026/render.cjs --qa --sample
node frontend/promo/studio-motion-2026/render.cjs --sample --sample-start 16.8 --sample-duration 13
node frontend/promo/studio-motion-2026/render.cjs --qa --export
node frontend/promo/studio-motion-2026/verify.cjs
```

默认样片从PPT立体展示开始，长度15秒；可指定任意起点与长度。全片编码2202帧，中间文件在`build/promo-motion/`，先生成静音画面，再混合原立体声音乐与程序音效，保持音量余量。

修改`film.js`的`defs`调整章节；`music.json`修改音乐片段；`CUES`数组将操作和音效关联到检测到的鼓点。使用确定性`frame(t)`与`ppt-motion.draw()`，同一时间的预览和导出画面一致。加入镜头后需检查场景起止、文本读完时间与PPT图示是否仍能看清。

需要重新捕获软件界面时，在完整项目中使用[上一版捕获说明](../studio-2026/README.md)，始终用临时账号和隔离数据目录。此包中的人物、邮箱、项目资料均为合成演示内容。

音乐、MP4、ZIP和中间文件仍不进入Git或PC安装包；Three.js与mp4-muxer各自许可保留。官方参考见`brief.md`链接的实际查阅记录。
