# 个人记忆助手 · 产品宣传片 2026

成片为60秒、1920×1080、30fps的H.264/AAC MP4，使用用户指定的《3 strikes》从24.961秒起的连续片段。奶油橙品牌、圆角猫咪图标、中文短标题，无旁白。

核心展示：对话记忆 → 个人档案 → 简历编辑与单页成果 → 论文素材与可编辑PPT → 待办 → 本地账号。

鼠标使用贝塞尔轨迹、按压缩放与扩散反馈；六处操作轻叠点击音；窗口使用Three.js透视运动，简历有推进特写和整页回拉，PPT成果用多层页面展开。音乐检测结果在`music.json`，主要切换和点击靠近检测到的瞬态位置。

## 文件与修改入口

| 文件 | 用途 |
| --- | --- |
| `index.html` | 本地网页播放入口，支持`?t=22.3`查看指定秒数 |
| `film.js` | 所有标题、配色、镜头、光标、分镜时刻与确定性逐帧编码 |
| `music.json` | 片段起点、节拍与检测到的低频瞬态 |
| `render.cjs` | 关键帧检查、12秒样片、60秒MP4导出 |
| `verify.cjs` | 浏览器加载成片、检查尺寸与时长、截取成片关键帧并播放到结尾 |
| `package_source.py` | 生成仅含宣传片素材与依赖的可编辑ZIP |
| `synthesize_clicks.py` | 标准库生成的短点击音，不调用模型 |
| `assets/` | 当前项目真实界面的合成数据截图、简历整页、论文图和PPT展示页 |
| `capture-ui.cjs` | 在完整项目中启动隔离后端，重新生成演示截图 |
| `make_demo_assets.py` / `demo-deck.json` | 合成论文、自制流程图与现有PPT渲染器的展示页 |
| `brief.md` | 制作约束与官方参考来源 |
| `scene-sheet.md` | 分镜、文案、操作和检查方法 |

成片输出为`frontend/promo/personal-memory-product-film-2026.mp4`；中间文件、关键帧、音轨和检查报告在`build/promo-studio/`。旧宣传片保留。

修改标题：编辑`film.js`中各场景的`copy()`/`text()`文本；修改镜头：调整`screen()`、`paperImage()`、`slideFan()`位置、宽度、旋转和时间曲线；调整节奏：修改`load()`内的`defs`和`CUES`。`frame(t)`只由时间决定，所以预览与导出使用同一份画面逻辑。

## 预览

在项目根目录或可编辑包根目录启动静态HTTP服务，无需启动真实软件后端：

```powershell
python -m http.server 8765 --directory frontend --bind 127.0.0.1
```

打开`http://127.0.0.1:8765/promo/studio-2026/index.html`，点击播放；音乐从所选位置开始，画面跟随音频时钟。查看单帧可打开`http://127.0.0.1:8765/promo/studio-2026/index.html?t=26.9`。交互预览播放背景音乐，导出MP4还包含合成点击音。

## 导出

需要Windows、Node.js、Python 3.10+、Edge或Chrome、FFmpeg与Playwright Core。已捕获的素材足够重新导出，**不需要个人数据、模型密钥或完整后端**。独立包按原`frontend/`目录结构提供依赖与音乐。

```powershell
Push-Location frontend/promo/studio-2026
npm install --no-save --package-lock=false playwright-core
Pop-Location
$env:FFMPEG_BIN = 'C:\工具\ffmpeg\bin\ffmpeg.exe'
$env:PYTHON_BIN = 'C:\Python311\python.exe'
# Chrome用户可替换；默认使用系统Edge路径。
# $env:CHROME_BIN = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
node frontend/promo/studio-2026/render.cjs --qa --sample
node frontend/promo/studio-2026/render.cjs --qa --export
node frontend/promo/studio-2026/verify.cjs
```

`--sample`导出前12秒到`build/promo-studio/style-sample.mp4`；`--export`导出1800帧，再混合音乐与点击音。FFmpeg使用显式环境变量或PATH；本机还兼容已有imageio-ffmpeg。Python优先显式变量、项目虚拟环境，最后PATH中的`python`。Playwright优先本地安装，本机可回退Codex运行时已有版本。临时HTTP服务和浏览器都由脚本关闭。

## 重新制作真实界面素材（仅完整项目）

先按项目运行手册安装后端、Vue简历与PPT Node依赖，并构建简历子应用；需要LibreOffice、PyMuPDF、Pillow及当前PPT渲染器。

```powershell
backend/.venv/Scripts/python.exe frontend/promo/studio-2026/make_demo_assets.py
node frontend/promo/studio-2026/capture-ui.cjs
```

捕获脚本使用临时`PM_DATA_DIR`和随机本地端口，创建虚构账号、项目、待办与简历，结束时关闭自己启动的后端。对话与大纲响应为预置演示内容；素材上传、截图标注、简历排版及PPT渲染使用当前实现。图为自制RAG流程图，并实际手动导入素材组，未声称合成PDF已自动提取出原图。演示速度不代表真实模型生成耗时。没有调用付费API，没有使用或修改真实用户资料。

音乐分析是可选重建步骤，需要NumPy、SciPy、imageio-ffmpeg，并依赖父目录既有`beats-60.json`；直接导出可使用已提供的`music.json`。

## 验收与来源

检查16张关键帧：构图、文字层级、名字和文件格式标签不遮挡、鼠标点击位置、简历主要工作特写、PPT原图与成果、结尾落版；之后用FFmpeg完整解码核对1800帧、60秒、1080p、30fps、立体声AAC及音频峰值，并用浏览器核对实际MP4关键时刻。

Three.js和mp4-muxer许可随原目录保留。本片不使用ThreeUI旧背景，但可编辑包保留所需Three.js和MP4库各自的许可。官方参考和创作判断详见`brief.md`；不复用其他公司影片片段。

交付ZIP含用户提供的音乐及合成演示素材，供本机修改；音乐、MP4、ZIP和检查产物不进入Git，安装包也不包含宣传片。
