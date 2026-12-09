# 开发与打包说明

接手导航：[完整运行步骤](OPERATIONS.md)、[当前架构与十二类难点](PROJECT_TECHNICAL_GUIDE.md)、[项目展示说明](PROJECT_PRESENTATION.md)。本文件保留构建速查；历史问题和验证记录在HANDOFF。

## 架构

后端使用 FastAPI、Pydantic、NumPy；主前端是原生 HTML/CSS/ES Module，无前端编译步骤。`backend/memory` 分工作记忆、对话摘要和长期档案，长期档案写 JSONL 与 NumPy 向量；`backend/todos.py` 单独维护待办状态。`backend/api` 暴露对话、记忆、待办、附件、导入、设置、AI 简历（`resume.py`：多简历 / AI 流式代理 / 记忆初稿 / 自定义模板库 / docx 导出）和 SSE 事件。安装版的 `packaging/launcher.py` 在本机启动 Uvicorn，再打开 Edge 应用窗口并提供托盘退出。

**AI 简历子应用**（`resume-app/`，Vue 3 + Vite + TypeScript + Ant Design Vue）：独立构建，产物拷贝到 `frontend/resume/` 后由 FastAPI 托管在 `/resume/`（含 SPA 回退）。主应用以 iframe 懒加载嵌入（第八选项卡）。**改子应用后必须**：

```powershell
cd resume-app
npm run build          # 含 vue-tsc 类型检查
cd ..
Copy-Item -Recurse resume-app\dist\* frontend\resume\
# 保留旧哈希资源，避免已打开页面失效；重启用户后台前先保护未落盘工作记忆
```

| 数据 | 源码运行 | Windows 安装版 |
| --- | --- | --- |
| 账号注册信息 | `backend/data/accounts.json` | `%LOCALAPPDATA%\PersonalMemory\data\accounts.json` |
| 记住登录状态 | 数据根目录 `local-session.json` | 同名文件，令牌由Windows DPAPI保护 |
| 每账号数据 | `backend/data/profiles/<账号ID>/` | `%LOCALAPPDATA%\PersonalMemory\data\profiles/<账号ID>/` |
| 配置、待办、记忆、向量 | 账号目录的 `settings.json`、`todos.json`、`memories.*.jsonl`、`vectors.npy`与`index.json` | 同样的账号目录结构 |
| 附件、简历、模板、PPT | 账号目录的 `attachments/`、`resumes/`、`resume_templates/`、`presentations/` | 同样的账号目录结构 |

设置 `PM_DATA_DIR` 可覆盖数据根目录，适合隔离测试和自定义存储。原根目录中的未绑定旧数据保持原样，新注册账号为空；不自动归属或迁移。账号目录内的旧单文件简历兼容逻辑仍保留。后端不启用跨域写入，宣传片写盘端点只有设置 `PM_ENABLE_PROMO_UPLOAD=1` 时才开放，安装包不包含宣传片文件。

## 账号作用域与备份

`backend/accounts.py`管理注册、600000轮PBKDF2哈希、会话、任务占用和账号中间件。`/api/auth/session`、注册和登录可匿名访问，其余`/api/`需会话；请求通过`ContextVar`绑定账号，不能改成全局可变当前用户。`AccountPath`动态解析目录，`ScopedProxy`懒加载各账号的配置、记忆、向量、摘要器、待办和事件总线。异步任务继承上下文，跨线程用`asyncio.to_thread`保留上下文，后台任务需`track_task`维持占用到实际结束。

前端原生`pmStorage`和Vue`accountStorage`按账号ID隔离缓存，请求携带`X-PM-Account`防止切换后的旧标签页写入新账号。SSE撤销旧会话；API返回`no-store`避免缓存个人文件。工作记忆与摘要游标持久化，登录后读取聊天历史。退出前同步简历并等待上传/生成/备份任务。

数据备份包含账号哈希验证信息，不包含本机自动登录令牌；通用ZIP中的验证信息独立AES保护，多账号子包也加密。恢复先核对所选本机账号的用户名与可移植密码验证值，再写数据；新设备账号需重新注册，不恢复注册表或自动创建账号。旧无账号证明备份拒绝直接导入。`allow_legacy_test_access`仅由旧接口单测设置，生产默认关闭，冻结程序强制禁用；不得增加请求或环境变量绕过。

## 旧版目录迁移（v1.0.10 起）

`api/legacy.py`提供登录后的`/api/backup/legacy/sources`、`preview`、`import`。发现当前数据根目录和旧LocalAppData目录，也支持用户明确填写其他绝对路径。只扫描旧版数据白名单，拒绝`profiles`目录、软链接/目录链接，不复制账号注册表、自动登录状态或旧备份。预览只返回数量与文件元数据指纹；导入必须当前账号ID和密码正确，指纹未变化，所有选中结构化文件预验证通过。先检查磁盘空间、复制到独立临时目录，再用当前账号密码生成完整AES安全备份，最后合并并重载服务，不改变源文件。

`legacy-claims.json`在根目录记录旧目录归属，首次明确导入后其他账号不可读取或再导入该目录。迁移占用期间中间件阻止其他写请求及切换。已有记忆合并不调用embedding，清除新条目原目录向量行号并使用关键词检索；空白记忆可保留源向量。`LocalEntries`按需读JSON，附件/论文/PPT/模板使用临时文件流式复制并原子替换；避免遍历`Mapping.items()`意外读入全部附件。迁移前备份`backups/before-legacy-*.zip`兼容正常恢复流程，密码为本次当前账号登录密码。

四项迁移测试覆盖全量与重复导入、向量/源文件保留、大文件不整块读入内存、安全备份可读取、选择性合并、其他账号隔离、错误凭据/过期指纹/账号目录拒绝、损坏结构/同名附件冲突写入前拦截和忙任务保护。浏览器端完整QA记录在`build/legacy-ui-results.json`，包含导入后简历可见、论文恢复、已有待办保留及900/700布局。冻结程序冒烟也实际调用迁移接口，只用临时合成数据。

## 源码启动命令

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

打开 `http://127.0.0.1:8000/`。开发 API 文档在 `/docs`，健康检查在 `/health`。建议把 `PM_DATA_DIR` 设为临时目录做手动测试，避免改动自己的记忆。

## Windows 安装包

需要 Windows、Python 3.11、Node/npm、Inno Setup 6、LibreOffice和`tools/poppler-24.08.0`。默认LibreOffice位置为`C:\Program Files\LibreOffice`，可用脚本的`-LibreOffice`指定。执行：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

当前版本为v1.0.14，统一来自`backend/version.py`；构建脚本读取后传给安装器，`write_version.py`生成程序PE版本资源。脚本自动构建Vue并只暂存本次新产物，以白名单复制主页面和全部必要样式（含career.css/responsive.css）、PPT资源、Node、LibreOffice和Poppler，再用PyInstaller生成程序。`audit_bundle.py`核对前端/Vue新构建、Python TLS库哈希并排除账号、会话、个人数据、SQLite任务、项目技能或本机密钥。隔离冒烟通过后，Inno Setup生成`dist/installer/PersonalMemory-Setup-1.0.14.exe`；图标验证同时检查程序及安装器的FileVersion或ProductVersion，Inno默认FileVersion可能留空。保留原AppId和产品名称，升级与卸载不清理外部数据。

注意原生工具的DLL冲突：Python自己的匹配OpenSSL对需显式打包，Poppler同名DLL保留在工具目录；冻结程序启动Node/LibreOffice/Poppler使用`external_programs.run_program`，在创建子进程期间清除并随后恢复PyInstaller的DLL搜索目录。PPT预览和质检说明必须进程内调用Python函数，不能以冻结程序的`sys.executable -m`启动模块；LibreOffice使用独立临时用户目录。

安装向导使用现代版式、品牌插画、中文说明、安装路径选择与可选桌面快捷方式。程序使用系统 Edge 的无地址栏窗口；若没有 Edge，回退到默认浏览器。关闭窗口时服务保留在托盘，退出托盘才停止服务。

图标原图保存在`packaging/branding/app-source.png`。`make_rounded_icon.ps1`使用Windows GDI+按当前1254×1254素材的徽章区域导出透明圆角；原图不修改，换新构图时需重新核对区域。`make_assets.py`转换为16/24/32/48/64/128/256像素ICO、512像素托盘PNG、网页favicon和向导图片；`verify_icons.py`核对各尺寸alpha及EXE/安装包嵌入资源，报告`build/icon-audit-1.0.14.json`，favicon参数cat2。

安装器另复制版本化`app-icon-1.0.14.ico`到程序目录，用IconFilename明确设置快捷方式。安装结束执行`repair_shortcuts.ps1`，只更新目标为本应用EXE的桌面/开始菜单/任务栏固定链接并通知Shell，保留原参数和工作目录；`test_shortcuts.ps1`在全新临时目录验证不改其他链接、重复安全和非法路径拒绝。Windows PowerShell5.1读取的脚本若含中文需保存UTF-8 BOM。不要以重启Explorer或删除全部图标缓存代替这项修复。

安装版Skill定义默认在`%LOCALAPPDATA%/PersonalMemory/.PsnMory/skills`，可由`PM_SKILLS_DIR`覆盖；打包冒烟也独立设置此目录。Node脚本优先使用随包Node；Python脚本以`--run-skill-python`启动独立冻结工作进程，记录UTF-8日志、转发参数、保留返回码和错误，不启动服务或触碰账号根目录。审批、快照与超时仍由Agent负责，额外依赖不自动安装。

## 验证

```powershell
$env:PM_DATA_DIR = Join-Path $env:TEMP ('pm-test-' + [guid]::NewGuid().ToString('N'))
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
Remove-Item Env:PM_DATA_DIR
```

本轮后端原379项检查378通过/1项Windows符号链接权限跳过，新增Python工作进程3项另行通过；现在发现测试共382项。必须使用全新绝对`PM_DATA_DIR`和`PM_SKILLS_DIR`。账号、Agent、岗位素材筛选、工作台、备份和输出均有回归；Vue类型/构建、AI流式处理及简历输出通过。主前端pm55，冻结程序在1920/1366/1280@DPR1.5窗口共41项页面/内嵌路由/编辑保存/PDF及Word导出检查通过；报告`build/packaged-ui-report-1.0.14.json`。

打包脚本额外运行`PersonalMemory.exe --smoke-result <临时文件>`，使用随机新目录核对版本、登录保护/账号隔离、备份任务进度、含agents的七类AES/通用ZIP预览与恢复、错误账号拒绝、岗位/简历关联、对话能力和Skill实际Python/Node执行，以及Node生成两页PPT、LibreOffice/Poppler预览和质检。报告为`build/packaged-smoke-1.0.14.json`与`build/bundle-audit-1.0.14.json`。不调用收费模型、不安装到用户现有目录或操作其数据；实际升级向导仍由用户运行。发布前核对`docs/RELEASE_REVIEW.md`。

## GitHub 预览包

```powershell
powershell -ExecutionPolicy Bypass -File packaging\prepare_github.ps1
```

输出 `dist/github-ready/personal-memory/` 和 `SHA256SUMS.txt`。这是历史的部分审核包导出器，未覆盖完整Vue子应用与PPT工具链，不能作为完整项目备份；完整源码应拉取私有GitHub仓库，维护见[GitHub说明](GITHUB.md)。2026-10-10用户已授权上传当前完整源码到该私有仓库；不上传真实数据、密钥、旧个人样例历史或安装包，不创建Release。第三方ThreeUI代码保留MIT许可文本，项目自身的开源许可证仍由项目所有者决定。
