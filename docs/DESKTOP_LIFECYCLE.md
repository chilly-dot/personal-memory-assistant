# Windows 桌面生命周期（1.0.15）

## 用户行为

- 设置 → 模型 API → 启动与窗口：开机自动运行默认关闭，切换后立即生效；按 Windows 用户保存，切换软件账号不会改变它。
- 开机自启只启动后台和托盘；正常双击快捷方式显示主界面。
- 同一 Windows 用户只运行一个后台、一个主窗口；反复启动通过本地控制接口唤回已有窗口。
- 点窗口 X 隐藏至托盘，编辑与任务仍在；托盘菜单“退出”才完全结束；Windows 注销/关机正常放行，不被隐藏逻辑阻止。
- 安装器发现运行中的软件，先询问是否允许退出。拒绝则取消安装；允许后自动完成退出和安装，完成页默认勾选启动新版本。
- 新版退出前同步简历；未保存编辑提供“返回保存 / 放弃并退出 / 取消”。“返回保存”取消本次退出和安装，用户保存后重新运行安装包即可，无需手动退出程序。
- 上传、生成、导出等任务未完成时拒绝退出，等待完成或在软件内取消后重试。
- 账号、记忆、待办、附件和模型配置仍在用户数据目录；安装只替换程序。已有自启开关保留，并修正可能变化的可执行文件路径。

## 实现

`backend/desktop_host.py` 使用 pywebview 6.1 / WebView2 管理单个原生窗口；loaded、closing、minimized、restored 事件控制唤回与隐藏。外部链接交给默认浏览器，文件下载开启。

`packaging/launcher.py` 在启动本地服务前获取按 Windows 用户命名的 Global 互斥锁；安装时另一个互斥锁阻止软件重新启动。第二次启动等待首实例发布控制地址，不依赖双方版本号相等，不启动新后台或浏览器窗口。固定优先复用上次 HTTP 端口，保留 WebView2 本地会话。

`backend/desktop.py` 把开机设置写入 HKCU Run 的 PersonalMemory 值，命令为带引号的可执行文件路径及 `--autostart`。普通网页开发模式显示“安装版中可用”。设置接口仍要求本地账号登录。

桌面控制服务只监听 127.0.0.1，随机端口、随机会话令牌，拒绝带 Origin 的网页请求；令牌只存在用户目录的 port.json。安装脚本核对目标 PID 的可执行文件路径，发送退出请求，等进程真正结束后才覆盖文件。不会 taskkill。取消、超时、失联和保存失败均停止安装。

退出先检查前端输入和简历同步，再在账号任务锁内检查所有账号的后台任务；检查通过后阻止新写入，避免“刚检查完又开始上传”的竞态。窗口关闭本身不会触发退出。

## 第一次升级旧版

1.0.14 及更早版本没有保存检查或退出控制接口。安装器明确提醒先保存并等待任务完成，或确认放弃未保存内容；同意后，以旧后台监听端口的 PID 和安装路径核实身份，向旧版 Edge 应用窗口发 WM_CLOSE，再向该进程的 personal-memory 托盘窗口发送 pystray 自己使用的 WM_STOP，让旧入口自行返回。浏览器取消关闭或进程未退出时停止安装。不会终止普通浏览器窗口或强制杀进程。

这是旧版的一次性兼容流程，无法补上旧进程本来没有的自动保存能力；以后从 1.0.15 升级走完整的保存检查与确认协议。

## 构建与验证

```powershell
$env:PM_DATA_DIR = Join-Path (Get-Location) 'build\desktop-tests-data'
$env:PM_SKILLS_DIR = Join-Path (Get-Location) 'build\desktop-tests-skills'
& backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests
& packaging\build.ps1 -Python backend\.venv\Scripts\python.exe `
  -InnoCompiler 'C:\Program Files\Inno Setup 6\ISCC.exe' `
  -LibreOffice 'E:\PersonalMemory\_internal\tools\LibreOffice' `
  -Poppler 'E:\PersonalMemory\_internal\tools\poppler-24.08.0'
```

以上运行工具路径是本次机器的实际位置；也可使用独立安装的 LibreOffice / Poppler。只读取现有程序的工具资源，不复制账号或运行数据。

构建包含资源与隐私审计、隔离账号的备份/恢复/PPT 渲染检查，以及隐藏原生窗口测试。原生测试确认隐藏启动、关闭保留单窗口、取消/返回保存保留输入、任务阻止退出和退出控制确认；这些检查通过后才制作安装包与 SHA256 文件。安装包不自动部署到开发者当前使用的安装目录。
