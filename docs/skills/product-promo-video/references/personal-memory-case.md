# 案例：个人记忆助手动态宣传片

这是技能来源案例，不固定其他产品的要求。本机项目位于 `H:/buffer/个人记忆助手/personal-memory`；换机时使用当前 checkout，不创建同名业务项目来满足路径。

## 工程入口

| 项目相对路径 | 用途 |
| --- | --- |
| frontend/promo/studio-motion-2026/README.md | 预览、样片、导出与验收命令 |
| frontend/promo/studio-motion-2026/film.js | 主分镜、文字、界面纹理、输入、相机与编码 |
| frontend/promo/studio-motion-2026/ppt-motion.js | 立体画廊、方法图、六页墙与收拢 |
| frontend/promo/studio-motion-2026/music.json | 片段与瞬态候选 |
| frontend/promo/studio-motion-2026/render.cjs | 关键帧、指定样片、全片与混音 |
| frontend/promo/studio-motion-2026/verify.cjs | 实际 MP4 浏览器跳转、截图和播放 |
| frontend/promo/studio-motion-2026/scene-sheet.md | 十五章分镜 |
| frontend/promo/studio-2026/capture-ui.cjs | 隔离后端、合成账号、真实界面捕获 |
| frontend/promo/studio-2026/assets/ | 复用的界面与合成成果素材 |
| HANDOFF.md §46–47 | 两版历史验收与限制 |

继续修改时先读新版 README，沿用可运行工程；不需重写全部脚本。旧版和新版独立保存。

## 怎样解决静态过多

用户反馈原 60 秒版左右构图重复、静态太多。新版主线：纸卡汇聚 → 对话输入/发送/回答 → 职责标签 → 原始笔记 → 编辑工作描述 → 专业简历 → 论文/原图 → 大纲核对 → 深色 PPT 画廊 → 方法图近景 → 六页展开/收拢 → 待办/账号 → 品牌。

聊天镜头先看输入再看回复；简历从编辑区连续移向预览；原图从纸面浮出并进入汇报；六页墙先停稳，再收拢。大标题与界面标题分开占位，片尾保持阅读时间。关键是连续因果关系，不是加快截图入场。

本次 73.4 秒、1920×1080、30fps、2202 帧。用户音乐 `frontend/promo/3-strikes.mp3` 从 24.961 秒开始，五个点击、十个短滑动、一个落点由 Python 合成。奶油橙与少量墨蓝反差来自本次确认方向。

所有账号、联系方式和资料均为合成演示内容，界面、简历模板、PPT 页面由当时真实软件输出；打字、回复、进度是模拟时间轴，不是新功能或真实模型速度。本次模型调用零。合成 PDF 当时未自动提取出图片，实际手动导入同一自制图并关联来源；不能宣传此次自动截取成功，没有真实实验效果指标。

验收包括样片、源关键帧、全片解码、26 个 MP4 时刻截图、Edge 播放到结束。mean -15.4dB/max -2.9dB 是该文件音量结果，非通用标准；4 倍速浏览器的三个丢帧没有被当作源文件缺帧。

## 继续制作

在完整项目根目录、依赖就绪后：

```text
node frontend/promo/studio-motion-2026/render.cjs --sample --sample-start 16.8 --sample-duration 13
node frontend/promo/studio-motion-2026/render.cjs --qa --export
node frontend/promo/studio-motion-2026/verify.cjs
```

用实际 `FFMPEG_BIN`、`PYTHON_BIN`、`CHROME_BIN` 配置工具；旧机器的 fallback 路径不能当通用环境。

新版成片在 `frontend/promo/personal-memory-product-film-motion-2026.mp4`；工程包在 `dist/promo/PersonalMemory-MotionFilm-2026-editable.zip`；验收在 `build/promo-motion/`。音乐、MP4 和临时产物未进入 Git 或安装包；技能只保存制作方法与工具，不复制用户音乐/成片，不默认对外发布。
