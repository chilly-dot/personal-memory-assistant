# 第一轮：自动检查、视觉回归和本机诊断

2026-11-20。范围为第一轮工程基础，不包含数据存储迁移、组织权限、云端监控或自动覆盖安装。

## 本地发布门禁

入口：`scripts/quality_gate.py`。检查按顺序执行，任何一步非零退出就将 `build/quality/gate.json` 标为 failed：

1. 后端完整 unittest 回归，使用新建的隔离数据、Skill、应用目录与 LocalAppData。
2. 对话 Markdown、简历输出和 AI worker 的前端逻辑测试。
3. 简历子应用 TypeScript/Vite 构建。
4. 五个关键页面的截图比较、布局约束和运行诊断下载流程。

`packaging/build.ps1` 已接入门禁，不能仅凭旧的通过记录继续打包；PyInstaller 执行前还会再次核对源码指纹。指纹覆盖后端、主前端、简历子应用、QA 基线/配置、依赖清单、工作流、脚本和打包源文件，排除运行数据、依赖目录及生成的构建文件。门禁运行期间源码变动也会使检查失败。

门禁是工作区工程检查，不是签名证明；能修改脚本的开发者也能修改门禁。仓库分支保护与 GitHub 管理权限属于另一层控制。

Windows 开发环境要求 Python 3.13、Node 24、Google Chrome，以及项目现有 Python 依赖。首次准备：

```powershell
packaging/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt -r packaging/requirements-build.txt
npm.cmd ci --prefix qa
npm.cmd ci --prefix resume-app
npm.cmd ci --prefix backend/pptgen/assets
packaging/.venv/Scripts/python.exe scripts/quality_gate.py
```

非默认 Chrome 路径设置 `PM_TEST_CHROME`；可通过 `PM_AGENT_BROWSER` 指定已安装的 agent-browser 原生可执行文件。QA 依赖固定为 agent-browser 0.39.1，带完整 npm lockfile，不增加应用运行时依赖。

日志与结果：`build/quality/gate.json`、`backend.log`、`markdown.log`、`resume-output.log`、`ai-worker.log`、`resume-build.log`、`visual.log`。

## 自动化工作流

`.github/workflows/quality.yml` 在 push、pull_request 或手动触发时运行 Windows 检查，失败和成功都会保存隔离测试证据。手动触发且勾选 build_installer 时，检查通过后才准备 Inno Setup/LibreOffice/Poppler 并制作安装包，最终作为 Actions artifact 保存，不自动覆盖用户安装，不创建公开 Release。

当前只写入了工作流配置，没有提交、推送或调用 GitHub Actions；远端执行结果需要实际触发后确认。首次远端运行应核对 Windows 镜像、Chrome/字体差异以及 Chocolatey 工具路径。仓库管理员可以将 quality job 设置为合并所需检查；本轮没有修改仓库设置。

## 视觉回归

入口：`scripts/visual_regression.py`；真实加载应用前端，使用 `scripts/qa_server.py` 提供的隔离合成资料，不调用真实模型、搜索或读取用户数据。

- 对话、记忆库、统计、Skill、PPT 共5个页面。
- 空数据、长内容、加载中、加载失败，共4种状态。
- 1440×960 与390×844两个窗口，共40张已查看的 PNG 基线，保存在 `qa/visual-baselines/`。
- 固定测试日期、关闭动画，隐藏时钟、SSE内容等波动区域。未隐藏需要验收的主要业务内容。
- 使用每个颜色通道35级阈值、2px边缘渲染容差，差异像素比例超过2.5%则失败。这是截图差异阈值，不是“页面相似度达到97.5%”的承诺。
- 独立检查页面横向溢出、统计标题图标尺寸、过程折叠及错误重试入口，避免截图容差掩盖明确的布局错误。
- 统计接口失败时必须显示加载失败，不能误显示为零数据；该问题在本轮实际测试时修复。

失败时查看 `build/quality/visual/` 中的实际图片、`-diff.png` 和 `results.json`。Windows/Chrome/字体升级可能引起需要人工核对的差异；CI不自动接受新图。

有意调整页面设计时，先生成候选基线：

```powershell
packaging/.venv/Scripts/python.exe scripts/visual_regression.py --update
```

**必须查看变更图片和diff后再将基线与代码一同提交**。创建基线成功不等于比较通过；随后必须再跑一次不带 `--update` 的完整门禁。

已执行故障注入：

```powershell
packaging/.venv/Scripts/python.exe scripts/visual_regression.py --module stats --inject-stats-regression
```

该命令仅在专用浏览器注入旧 `.stats-chart-card svg` 规则，应当以非零退出；实际确认由“统计标题图标尺寸”断言拦截。该命令不能与 `--update` 一起使用。证据：`build/visual-negative.log`、`build/visual-negative-results.json`、`build/quality/visual/injected-stats-regression.png`。

首次严格逐像素比较曾因移动端重绘差异失败；原失败日志保留为 `build/round1-quality-gate.log`。后续比较器显式处理边缘差异，并增加同图、微小边缘变化、大幅位移、颜色变化、不同图片尺寸的测试；没有通过覆盖失败基线来接受问题。

## 本机运行诊断

设置 → 运行诊断，可刷新当前账号的最近事件/错误数和请求P95，主动点击“导出脱敏诊断包”。没有远程接收端，也不自动上传。

实现：`backend/diagnostics.py`、`backend/api/diagnostics.py`。

- 每个 API 请求由程序生成 `X-Request-ID`，不信任客户端提供的请求编号。
- 在HTTP、模型传输、对话工具、Agent任务事件和PPT阶段记录间关联 trace_id / task_id。
- API只记录已声明的路由模板，例如 `/api/.../{identity}`，不记录实际参数或query。
- 字段白名单仅允许版本、时间、耗时、状态、固定错误码、编号、预定义工具/阶段等；不抓取请求体、提示词、回复、用户名、密钥、文件内容、模型URL或原始异常文本。
- SSE的连接时长不混进请求P95；诊断查询和导出不对自身计数。该P95来自本账号最近事件窗口中的HTTP样本，不是整机或生产SLA指标。
- 每账号3个约512KiB的轮转文件，最多导出最近1000条事件。轮转阈值允许多一条记录的大小。
- 导出只包含白名单 `diagnostics.json` 和说明文件，不打包原有应用日志、设置、附件或任务正文。
- 未登录不能访问；不同账号不能获取对方诊断；记录写盘失败不会阻断原业务。
- 未处理的请求异常返回通用错误及请求编号，不将原始异常正文带给用户。

原有应用日志和执行详情仍供本机使用，**本轮没有重写所有旧日志的内容**；不要将原日志误当成这个脱敏诊断包。元数据仍可能反映操作时间，下载后应查看内容再决定是否分享。

## 验收记录与范围

新增诊断、门禁与图像比较测试；当前完整后端回归为638项，其中636通过、2项Windows符号链接权限跳过。完整本地门禁最终结果以 `build/quality/gate.json` 的状态、源码指纹和各步骤日志为准。视觉与诊断下载的逐项结果见 `build/quality/visual/results.json`。

最终完整门禁已通过（2026-11-20），`--verify-existing` 再次确认与当前源码一致：

| 检查 | 实际结果 | 耗时 |
|---|---|---:|
| 后端 | 638项：636通过、2项权限跳过 | 83.08秒 |
| Markdown | 4项通过 | 0.18秒 |
| 简历输出 | 回归通过 | 1.36秒 |
| AI worker | 4项通过 | 0.66秒 |
| 简历构建 | TypeScript/Vite通过 | 23.04秒 |
| 页面与诊断 | 40组截图比较及诊断下载断言通过 | 433.13秒 |

本次源码指纹为 `0a66bc2209d29ae51df6d68e4db1737054bc974936072ee0c0b1466899a56a23`。摘要证据：`build/quality-round1-verification.json`。运行诊断页面截图为 `build/quality/visual/diagnostics-ui.png`，合成测试下载产物为同目录 `diagnostics.zip`。源码预览已重新加载，地址为 http://127.0.0.1:8000/；保存输入后刷新页面即可查看。

没有重新进行RAG大规模质量评测、真实付费模型任务或安装版全部验收；本轮源码变更尚未纳入新的安装包，现有1.0.25安装包保持原样。
