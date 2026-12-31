# 天涯明月刀 · 本地离线版（v0.5 · WeGame 12-29 适配）

> **免费开源声明 · 防闲鱼倒卖**：本离线端与一体化总控台由 **二狗** 在 GitHub（`https://github.com/fortuneCookieGO/idaodao`）**完全免费维护更新**，绝无闲鱼、淘宝、拼多多等任何收费代理或「包更新」服务。如果您是花钱购买的，说明遇到倒卖，请**直接申请退款并举报**！

> **本地断网单机 · 零黑框一体化总控台 · 内置在线更新与 4 层存档保护**  
> 本项目提供完整的天刀本地离线原生服务端、Frida 内存桥接适配、Rust 混合加速模块（`td_native_rs.pyd`）以及可视化桌面总控台（内置 GM 百宝箱、角色/存档管理、离线话本导航与 GitHub Release 一键更新）。

---

## 一、目录结构

```text
idaodao/
├── README.md                  # 项目说明与快速上手
├── 天刀本地控制台.cmd           # 一键启动可视化桌面总控台（零黑框 CMD）
├── 本地离线说明.txt             # 离线启动、WFP 隔离与常见问题说明
├── GM工具说明.txt              # 内置 GM 百宝箱功能说明
├── docs/                      # 机制审计报告、话本与技能修复进度文档
└── analysis/
    └── codex_takeover/        # 核心离线服务端、总控台、Frida 适配、测试与静态数据
        ├── launcher_server.py       # 本地总控台 Web 服务（127.0.0.1:18765）
        ├── launcher_ui.html         # 桌面总控台界面（含在线更新面板）
        ├── release_updater.py       # GitHub Release 检测、拉取、备份与回滚校验
        ├── offline_prototype.py     # 离线启动与 Frida 注入编排
        ├── wegame_1223_hooks.py     # 多版本客户端适配路由（12-23 / 12-28 / 12-29）
        ├── wegame_*_patches.json    # 各版本客户端 RawSocket / UI Tick 补丁表
        ├── rust_core/               # Rust 混合加速源码
        └── static/                  # 地形/NPC 桥接脚本与配置表
```

---

## 二、支持客户端版本（不修改客户端任何磁盘文件）

| 客户端版本 | 主程序 (`XVersion\WuXia_Client_dx12.exe`) | 状态 |
|---|---|---|
| **WeGame 2026-12-29 DX12** (`v2.2.5285.0`) | `2ef090346a...` | 已适配 |
| **WeGame 2026-12-28 DX12** (`v2.2.5283.0`) | `e53b766b7b...` | 已适配 |
| **WeGame 2026-12-23 DX12** | `ae1ffae2f4...` | 已适配 |
| **2026-10-26 归档 DX12** | 原版归档 | 已适配 |

---

## 三、快速上手

### 方式一：下载开箱即用包（推荐，无需安装 Python）
1. 前往 [GitHub Releases](https://github.com/fortuneCookieGO/idaodao/releases/latest) 下载 `Tiandao_Offline_v0.5_WeGame1229_Portable.zip`。
2. 解压到任意目录（内置绿色 Python 3.14 + Frida，无需放到客户端目录）。
3. 双击根目录 **`天刀本地控制台.cmd`**，在「游戏客户端路径」选择客户端主程序 `XVersion\WuXia_Client_dx12.exe` 并保存。
4. 点击 **「踏入江湖 · 启动游戏」**（允许一次 UAC 管理员授权以启用本地注入与 WFP 断网隔离）。

### 方式二：从 Git 仓库运行
```powershell
git clone https://github.com/fortuneCookieGO/idaodao.git
cd idaodao\analysis\codex_takeover
pip install -r requirements.txt
```
然后回到仓库根目录双击 **`天刀本地控制台.cmd`** 即可。

---

## 四、控制台在线更新与本地存档保护

控制台内置 **「GitHub Release 在线更新」** 卡片，支持自动检测最新版本并优先拉取轻量增量补丁包（`tiandao_patch_*.zip`），全程提供 4 层本地存档保护：

1. **绝不覆盖用户数据**：自动跳过角色存档（`role_inventory_*.mall.json`）、角色列表（`offline_roles.json`）、活动/服务器进度（`role_*.json` / `server_*.json`）、控制台配置、GM 数据库与备份目录。
2. **更新前自动双备份**：拉取更新前自动快照全部本地存档至 `backups/pre_update_<tag>_<ts>/`，并生成控制台可直接一键恢复的存档副本。
3. **更新后真实加载校验**：以独立子进程使用**新版代码**逐一真实加载本地全部角色存档，并校验用户文件 SHA256 与 JSON 完整性。
4. **失败自动回滚**：任一本地存档校验异常时自动完整回滚本次更新，确保存档 100% 可用。

---

> 仅供本地离线学习与技术研究参考。
