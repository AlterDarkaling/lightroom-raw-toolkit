# RAW & JPG 摄影清理与星标工具箱

[English](README.md) | [简体中文](README.zh-CN.md)

一款通用、安全的 **Windows / macOS** 跨平台 **RAW + JPG/HEIF** 摄影后期辅助工具：把无星老旧 RAW 安全移入**系统回收站 / 废纸篓**或可撤销的 **`_ToDelete_Staging` 隔离区**，支持在软件内极速看图、A/B 对比并直接写 `0–5` 星 `.xmp`，也能把修图软件里的星标安全同步写入对应 JPG 照片——支持 **Lightroom、Capture One、Luminar Neo、Adobe Bridge / Camera Raw、索尼 IED、像素蛋糕、影像之匠** 等工作流，并明确标明各国产云修/加密软件的使用边界。

## 核心功能

- **`[1]` 清理无星标 RAW 文件**：按日期或最近天数清理老旧无星 RAW（及安全的 `.acr` 缓存）至**系统回收站 / 废纸篓**或 **`_ToDelete_Staging` 隔离区**，自动保护打星、颜色标签（LR `.lrcat` / XMP `Label` / PM `ColorClass`）、已调色 XMP（`crs:HasSettings`/`HasCrop`）与同名 JPG/HEIF。支持兄妹目录 `RAW/`+`JPG/` 配对及可选混合目录孤立 RAW 清理。
- **`[2]` 将星标同步写入 JPG**：自动汇总修图软件数据库或同目录 RAW / `.xmp` 中的星标，安全写回对应 JPG/HEIF（让资源管理器/访达和相册直接显示星级），或可选只写 `.xmp` 边车完全不改 JPG。
- **`[3]` 一键还原与回滚**：支持从 `backups\` 无损还原原 JPG 及修改时间；也支持从 `_ToDelete_Staging` 隔离区按单张或整批还原 RAW（原位已有同名文件自动跳过），或复核无误后整批移入回收站。
- **原生极速 RAW 预览与交互灯箱**：零子进程直读内嵌 JPEG（`.ARW`/`.CR2`/`.NEF`/`.DNG`/`.CR3`），带上限持久化 LRU 磁盘缓存、自适应瀑布网格、目录筛选芯片、文件名搜索、星标/孤立筛选、**A/B 分屏对比**（`C` / 锁定 `P`）、点击/滚轮 1:1 放大（`Z`）、异步 EXIF 栏（`I`）及 **`0–5` 星直接写 `.xmp`**（★1+ 自动保护不删）。

## 支持的软件与使用边界

| 软件 / 工作流 | 清理无星 RAW `[1]` | 星标写入 JPG `[2]` | 使用说明与边界提醒 |
|---|---|---|---|
| **Adobe Lightroom Classic** | 直接支持 | 直接支持 | 直读 `.lrcat`（忘了按 `Ctrl+S` 也能识别）以及 `.xmp` 边车。 |
| **Capture One** | 直接支持 | 直接支持 | 直读 `.cocatalogdb` / `.cosessiondb` 及 `.xmp`；建议先关闭软件再运行（`.cos` 文件只存调色不存星标）。 |
| **像素蛋糕 (PixCake)** | 支持本地项目 | 支持本地项目 | 自动识别多版本客户端本地 `project.db` 的星标与选片标记（自动排除废片箱）。仅存在云端协同或原图路径不一致的项目无法识别。 |
| **影像之匠 (PixPretty)** | 支持本地项目 | 支持本地项目 | 直读本地项目库 `projects_v4.db` 中的星标（`1–5 星`）与旗标，自动排除废片与已删项目；仅云端未落盘的选片无法读取。 |
| **Luminar Neo** | 直接支持 | 直接支持 | 直读 `.luminarneo` 目录中的星标与收藏（爱心）标记，并自动过滤废片箱；建议先关闭软件确保最新写入落盘。 |
| **Adobe Bridge / Camera Raw / FastRawViewer / Photo Mechanic** | 直接支持 | 直接支持 | 自动读取同目录 `.xmp` 边车与内嵌星标。 |
| **digiKam / darktable / XnView MP / ACDSee** | 支持 `.xmp` / 写入文件后 | 支持 `.xmp` / 写入文件后 | 若开启「写入 XMP 边车 / 元数据到图片」（含 digiKam / darktable 留用旗标 `PickLabel=3`）即可直接识别；仅存在默认私有缓存库时需先执行“更新文件元数据”。 |
| **索尼官方 IED & 机身标星** | 支持（有边界） | 支持（有边界） | 可直接识别相机写入 `.ARW` 内部的索尼机身星标；在电脑端 IED Viewer 里新打的星标需先点 **文件 → 将评价/颜色标签导出为 XMP 信息**。 |
| **魔镜修图 5（海草云 / 婚礼纪）** | 不支持直读库 | 不支持直读库 | 本地工单使用加密数据库，外部无法直读。请先导出已选成片，或先用 LR / Bridge / 像素蛋糕 / 影像之匠选片打星后再进魔镜修图，切勿在未导出前清理 RAW。 |
| **美图云修 / 光影魔术手** | 仅支持导出标准元数据后 | 仅支持读取导出星标后 | 私有工程与云端记录不写标准 `.xmp`；只要未把星标写进 `.xmp` 或输出图片的 EXIF，就请先导出成片或换前置工具打星再清理。 |
| **像素芝士 / 享像派 / 喔图 / 拍立享等云选片** | 不支持云端直读 | 不支持云端直读 | 本地客户端只做传图/打印队列，选片数据在云端。请先下载或同步客户选片清单，再对照清理 RAW。 |
| **Eagle / Billfish** | 仅原文件夹直连生效 | — | 若使用“复制到独立素材库”模式，星标只保存在素材库副本中，不会回到原拍摄目录。 |

## 安全设计

- **只进回收站**：绝不直接永久删除文件，清理错了随时去回收站找回。
- **纯 RAW 与损坏文件自动保护**：没有同名 JPG/HEIF 的纯 RAW，以及损坏或被占用的文件，默认全部安全保留。
- **操作前先看预览**：每次都会展示文件夹汇总、待删格式分布和前 10 个文件明细（支持输入 `V` 看全部），必须手动输入 `Y` + 回车才会真正执行。
- **对备份网盘友好**：写星标时自动跳过已有相同星标的 JPG、自动保留原文件修改时间、原图备份统一放在工具箱 `backups\` 目录（不在照片文件夹里留 `.jpg_original` 垃圾文件）；也支持只写 `.xmp` 边车，做到零 JPG 改动。
- **同名照片不串星**：严格按“文件夹路径 + 文件名”匹配，不同日期的 `DSC00001.JPG` 绝不会串星。

## 快速上手

### 方式 A：极简桌面端 GUI（跨平台 Windows / macOS，下载即用）

内置 7 套统一主题（`跟随系统`、`极简日光`、`夜间暗房`、`纯白极简`、`纯黑极简`、`富士经典`、`暖调胶片`）、拖拽照片目录、原生极速 RAW 缩略图预览、搜索与星标/孤立筛选、A/B 对比灯箱、`0–5` 星直写 `.xmp`、隔离区暂存/还原、按文件夹或单张勾选，以及内置 ExifTool 支持。

**快捷键（网格与灯箱通用）：**
- `←/→/↑/↓`、`WASD`、`PageUp` / `PageDown`：切换上下张
- `Space` / `X`：切换勾选状态
- `Enter`：打开灯箱大图检查
- `0–5`：写入 `.xmp` 星标（`1–5★` 自动保护 RAW 不被清理）
- `Z`：1:1 放大/适应窗口（滚轮缩放、拖拽平移） · `C`：A/B 对比 · `P`：锁定 `B→A` · `I`：显示/隐藏 EXIF 栏

1. **下载免安装独立包（推荐，无需配置 Python）**：
   - 前往 [GitHub Releases](https://github.com/AlterDarkaling/lightroom-raw-toolkit/releases) 下载对应平台包：
     - **Windows 绿色版**：下载 `LightroomRawToolkit-win-x64.zip` 解压后直接双击 **`LightroomRawToolkit.exe`**（已内置 ExifTool，开箱即用）
     - **macOS 版（Apple Silicon `arm64`）**：下载 `LightroomRawToolkit-macos-arm64.dmg` 将 **`LightroomRawToolkit.app`** 拖入应用程序（已内嵌 ExifTool）。因当前发行包暂未进行开发者签名/公证，首次打开若被 Gatekeeper 拦截，可执行一次：
       ```bash
       xattr -dr com.apple.quarantine /Applications/LightroomRawToolkit.app
       ```
2. **或从源码运行 / 本地构建（需要 Python `3.10+`）**：
   ```bash
   pip install -r requirements-gui.txt
   ```
   - **Windows**：双击 **`Start-GUI.bat`**（或把照片目录拖到 `Start-GUI.bat` 上）
   - **macOS**：双击 **`Start-GUI.command`**（或在终端运行 `python3 -m app.main`；若无内置 ExifTool 可选 `brew install exiftool`）
   - 本地打包脚本（需先 `pip install pyinstaller`）：`scripts\Build-WindowsGui.ps1`（Windows）/ `bash scripts/build_macos_gui.sh`（macOS）
3. 点击 **“1. 扫描并预览”** 查看分组统计与缩略图（双击或按 `Enter` 打开灯箱核对），确认无误后再点执行。

> **macOS 说明**：Lightroom、Capture One、相机机身/XMP 元数据与系统废纸篓已完成跨平台适配；像素蛋糕、影像之匠、Luminar Neo 在 macOS 上的客户端目录为实验性兼容。
> **CLI 差异说明**：Windows PowerShell 命令行版覆盖核心清理/同步/JPG 回滚；隔离区暂存还原、已调色 XMP 保护、颜色标签保护、兄妹目录 `RAW/`+`JPG/` 配对及 `0–5` 星打分功能位于桌面端 GUI。

### 方式 B：Windows 命令行菜单版

**准备环境**：Windows 10 / 11（首次启动可**自动安装 ExifTool**；读取桌面软件数据库需要 Python 3 或 `sqlite3.exe`）。

1. 双击根目录下的 **`Start-Toolkit.bat`**（或直接把照片文件夹拖到 `Start-Toolkit.bat` 图标上）。
2. 如果还没装 ExifTool，启动时会主动询问，直接按回车或 `Y` 即可自动从官网下载并配置进 `tools\`（也可在终端运行 `winget install OliverBetz.ExifTool`）。
3. 按菜单选择即可：`[1]` 清理 RAW、`[2]` 同步 JPG 星标、`[3]` 一键回滚备份、`[4]` 切换照片文件夹、`[L]` 切换中英文。工具会自动记住你上次使用的文件夹和语言。

## 支持的 RAW 格式

索尼 (`.ARW`)、佳能 (`.CR2`, `.CR3`)、尼康 (`.NEF`, `.NRW`)、富士 (`.RAF`)、奥林巴斯 (`.ORF`)、松下 (`.RW2`)、宾得 (`.PEF`)、三星 (`.SRW`)、大疆 / Adobe (`.DNG`)。

---

<details>
<summary>进阶：命令行用法与测试</summary>

```powershell
# 预览清理早于指定日期的无星 RAW（仅预览，不删文件）
.\scripts\Clean-RawToRecycleBin.ps1 -RootPath "D:\Photos\2026" -BeforeDate 2026-10-26 -DryRun

# 非日期命名文件夹：按文件修改时间保留最近 60 天
.\scripts\Clean-RawToRecycleBin.ps1 -RootPath "D:\Photos\Misc" -UseFileDate -KeepRecentDays 60 -DryRun

# 不依赖任何数据库，直接从同目录 RAW/.xmp 同步星标到 JPG
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -RatingSource files -DryRun

# 预览恢复最近 30 天或单个子文件夹的 JPG 星标
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -RecentDays 30 -DryRun
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -SubFolder "2026-11-22"

# 仅写 .xmp 边车（完全不改动 JPG 文件）
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -SidecarOnly

# 从 backups\ 交互选择备份并回滚
.\scripts\Rollback-JpgBackup.ps1

# 运行 Python GUI 单元与冒烟测试（无头模式）
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests_py -v

# 运行隔离自动化 PowerShell 测试（所有测试文件仅在 %TEMP% 中生成）
powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\Run-Tests.ps1
```

</details>

## 开源协议

[MIT License](LICENSE) · 随包分发的第三方组件许可证说明见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)（Qt6 LGPLv3、ExifTool、Strawberry Perl GPLv3、Pillow、Send2Trash）。
