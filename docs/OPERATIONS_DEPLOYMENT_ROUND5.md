# 第五轮：权限、HTTPS部署与运行自检

2026-12-03。本轮改进源码，使用临时合成账号、临时证书和数据进行测试；没有调用付费模型、重启用户团队服务、改变系统证书信任或防火墙，也没有生成安装包。

## 权限与登录

- 共享资料上传和个人记忆分享要求editor及以上角色，在业务文档提取、读取待分享记忆之前检查；最终保存仍重新检查权限，不能通过旧页面绕过成员权限变化。此处不是在宣称HTTP multipart接收层完全不接收数据。
- 限制登录密码输入长度至128字符，避免超长输入进入密码散列；原有密码校验、限流和独立会话保留。
- 局域网账号右上角新增“登录会话”，列出当前账号的浏览器会话及登录、到期时间，区分当前浏览器。界面不声称能识别设备名称、IP或持有人。
- 可以撤销指定会话：撤销其他会话不退出当前浏览器，撤销当前会话后回到登录页；不能列出或撤销其他账号会话。公开会话编号不是登录token，也不返回原token或数据库token摘要。
- 新会话管理接口核对当前页面账号标记；同一浏览器切换账号后，旧页面不能继续按旧身份管理新账号会话，需刷新后再操作。
- 撤销阻止后续请求，SSE沿用现有重新鉴权机制；不保证撤回已经发送的内容或取消此前已批准的后台任务。
- 响应增加nosniff、同源Referrer及同源嵌入限制。采用SAMEORIGIN和`frame-ancestors 'self'`，保留简历等本软件同源子页面嵌入，拒绝跨站嵌套；这不是完整脚本来源CSP或通用XSS防御。

## 配置与证书检查

局域网启动时检查服务和模型允许来源：必须是明确的HTTPS来源，不得含用户名/密码、业务路径、查询、片段或通配符；缺少服务允许地址时在启动阶段失败，不继续启动后台预热。

证书检查使用Python SSL MemoryBIO完成本地客户端/服务端握手，检查证书与私钥、访问地址匹配和当前有效期，无需绑定网络端口。客户端仍验证证书，不通过关闭验证来接受错误地址或过期证书。显式构造验证上下文，避免`SSLKEYLOGFILE`环境变量导致自检偷偷写出密钥日志。实现依据：[Python SSL官方文档](https://docs.python.org/3/library/ssl.html#memory-bio-support)。

新增只读预检，使用已经存在的证书和数据目录：

```powershell
# 替换为部署电脑的实际局域网IP和既有独立团队数据目录。
packaging/.venv/Scripts/python.exe -m backend.team_server --lan-ip 192.168.1.20 --data-dir D:/PersonalMemoryTeam/data --check

# 自备证书时同时指定证书与私钥。
packaging/.venv/Scripts/python.exe -m backend.team_server --lan-ip 192.168.1.20 --data-dir D:/PersonalMemoryTeam/data --cert D:/PersonalMemoryTeam/tls/server.crt --key D:/PersonalMemoryTeam/tls/server.key --check

# 原PowerShell启动脚本也支持检查模式。
./scripts/start-team-server.ps1 -LanIp 192.168.1.20 -DataDirectory D:/PersonalMemoryTeam/data -Check
```

检查模式不生成证书、不创建数据目录、不写service-info、不启动服务；新部署未初始化时检查会说明缺少资源，首次正常启动仍使用原流程。预检通过不证明端口空闲、目录可写、浏览器已信任证书或另一台电脑可达。此轮没有替用户自动更新既有证书。

## 存活与就绪分开

| 接口/命令 | 用途与权限 |
|---|---|
| `GET /health` | 原有公开存活检查，返回版本，不含业务资料 |
| `GET /api/teams/organizations/{org}/readiness` | 团队admin/owner，检查数据目录、磁盘余量、团队/会话SQLite结构及预期表结构；可判定的不就绪返回503 |
| `scripts/team_doctor.py --data-dir ...` | 本机只读诊断，增加存储就绪检查；原索引与附件结构检查保留 |
| `scripts/team_doctor.py --data-dir ... --url https://... --cert ...` | 指定公开证书验证HTTPS，同时确认响应符合本软件health结构，而不只是任意HTTP 200 |

就绪检查不触发数据库迁移或自动修复；权限查询也用只读连接。结果不输出业务正文、文件路径、账号列表或凭据。HTTP请求本身仍会按原机制写脱敏运行观测记录，“只读”指不修改业务数据库、证书或配置，不是关闭运行日志。

尚不存在的数据库明确不创建、不代表已经初始化；损坏、预期表缺失或不支持的团队版本判不就绪。角色存储损坏无法鉴权时拒绝请求，使用本机doctor进一步检查。检查不调用模型、验证备份恢复、检验完整附件哈希或证明目录可写；低磁盘阈值为512 MiB。

## 验证及边界

- 完整后端884项：882通过，2项平台权限条件跳过。首次回归暴露测试临时SQLite连接未关闭及旧预热测试缺少允许来源，均修复后重跑。
- 前端17项通过。新增权限/部署专项8项覆盖只读成员提前拒绝、跨账号会话隔离、独立撤销、就绪权限、数据库损坏/错误结构、配置启动失败、真实证书错地址/过期/错私钥、只读CLI及无密钥日志副作用。
- 后补的就绪权限查询不迁移旧库、SSLKEYLOGFILE不产生文件、旧页面账号标记校验，通过后续8项专项复测；它们晚于完整回归加载时间，记录单独保留，没有称为完整发布门禁。最终版本另重跑同机HTTPS浏览器7项检查通过。
- 实际临时HTTPS服务与浏览器7项检查通过：严格证书验证的Python客户端存活请求、注册、浏览器登录、三个独立会话、窄屏、撤销其他会话与当前会话。
- 浏览器测试为临时自签名证书在独立测试会话中忽略证书提示；Python客户端另外严格验证公开证书。没有改变操作系统信任，更没有把该浏览器设置当作生产配置。
- 测试均在同机回环地址完成，不证明物理跨电脑可达、高可用、反向代理、长期负载或完整互联网安全审计。没有运行新的付费模型或完整安装器发布门禁。

免费复现：

```powershell
packaging/.venv/Scripts/python.exe -m unittest backend.tests.test_deployment_round5
node --test frontend/tests/*.test.mjs
# Windows、Chrome、项目qa依赖及OpenSSL已安装时，启动临时回环HTTPS服务并自动清理。
packaging/.venv/Scripts/python.exe scripts/verify_deployment_ui.py
```

本机日志为 `build/round5-backend-final.log`、`build/round5-final-permissions.log`、`build/round5-frontend-final.log`、`build/round5-ui.log`；桌面和手机预览在 `build/round5-ui/`，最终记录为 `build/round5-validation.json`。运行资料不自动提交源码仓库。

按当前路线，下一轮是第六轮：集中打磨使用体验、使用文档、演示数据和实习项目展示，之后转为根据真实使用问题迭代。
