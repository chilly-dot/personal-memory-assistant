# Harness 第一轮开发验证（2026-12-08）

本报告只描述本机合成数据验证。Windows 1.0.28 发布门禁不适用于本轮新增源码；本轮没有重发 Windows 安装器。

| 验证 | 结果 | 范围 |
|---|---:|---|
| 移动协议后端 | 11/11 | 配对审批、撤销、账号隔离、HTTPS服务模式、重复提交、过期、冲突、删除、事务回滚和重复事项 |
| 原待办 | 5/5 | 既有待办行为回归 |
| 原账号/事务/备份 | 25/25 | `test_core_transactions.py`、`test_accounts.py`、`test_backup_export.py` |
| 原核心流程与故障 | 9/9 | `test_core_journey.py`、`test_core_business_failures.py` |
| 原前端单元回归 | 97/97 | 现有前端测试集 |
| Android JVM 协议单元测试 | 4/4 | HTTPS地址限制、操作标识、乐观视图、双方内容保留 |
| 真实 Chrome + API | 13/13 | 桌面生成码、原生协议申请、界面批准/撤销、文本渲染、浏览器存储、四种窗口尺寸 |

浏览器使用独立临时服务和合成账号。1440×960、1024×768、768×1024、390×844 均未横向溢出，设备/诊断设置页切换时公共外框宽高差小于2px；已人工检查桌面和窄屏截图。结果与图片在 `build/mobile-ui/`。这是 Windows Chrome 的视口测试，不等于 iQOO 真机验收。

Android debug APK 已通过 Gradle 编译、4项 JVM 测试及 Android `apksigner` v2 签名检查。仅声明 INTERNET 权限，min API 26，target API 35。仍需在用户的 Android 17 手机上验证安装启动、Keystore、SQLite持久化、杀进程恢复与网络重连；JVM测试未覆盖 Android 实机存储与系统权限行为。开发包不作为正式签名/应用商店交付。

## 数据与微基准

`scripts/benchmark_mobile_sync.py` 在独立 SQLite 临时库预置12项待办，提交40项手机新建操作、40次原操作重放、20次过期版本写入。最终52项，重复项0；过期写入20/20被拒绝。模型调用0次，费用0元。

本次40个样本的本机协议延迟：

| 操作 | P50 | P95 |
|---|---:|---:|
| 新建提交 | 220.12ms | 301.46ms |
| 重放回执 | 1.81ms | 3.64ms |
| 读取全量变更日志 | 3.47ms | 5.92ms |

这些数字来自本机存储协议调用，运行时同时存在构建负载。它们不包含HTTP、VPN、移动网络、手机存储或后台唤醒延迟，不是生产SLA。原始报告在 `build/mobile-metrics/report.json`。

## 未完成的验收

- 云资源选型、购买与实际 Linux 部署；系统密钥保护、自动备份和恢复演练。
- iQOO Neo9（用户提供 Android 17）与 Windows 11 实机跨网络联调；目前未安装或配置用户两端的 Tailscale。
- Android 持久 outbox/游标/Keystore 的实机杀进程与重启测试。
- 设备后台同步、授权通知采集、日常提醒、Windows终端与手机操作节点，均为后续阶段。
- 独立 Windows 安装版与云端双数据库同步桥尚未实现；当前桌面入口是同一服务的浏览器界面。

下一轮建议采用云端协调服务和手机/Windows设备节点，详见 [部署取舍与实现契约](HARNESS_PHASE1.md)。
