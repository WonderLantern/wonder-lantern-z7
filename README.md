# Wonder Lantern Z7 v2.2

[English](README.en.md)

本仓库是面向 **尼康 Z7 一代 C 3.80 固件** 的独立研究分支。用户自行提供原厂 `Z_7_0380.bin`。v2.2（ABI 8）构建得到机身固件 `EG161080.BIN`、卡模块 `Z7APP.BIN` 和设置记录 `Z7CONFIG.DAT`。[实现与验证](docs/SIDELOADING.md)

另外也可以尝试项目 https://github.com/tylermcm/nikon-z7-extensions

**实验性固件可能存在数据丢失、死机、失去官方质保等风险。如果您选择接受并使用了我的固件，则出现的任何问题，本人不负任何责任。** [风险说明](RISK_NOTICE.md)

尽管目前所有版本在我的 z7 上均运行正常，仍有两位测试者在使用先前版本固件时遇到**严重故障**：一位测试者在带着尼康 z24-200 镜头升级固件后遇到镜头对焦问题，另一位测试者在使用 v2.1.7-alpha 固件时遇到偶发性黑屏/快门错误，目前尚不明确这些故障是否由自定义固件产生/由自定义固件的哪些修改产生（v2.2 版本修复了一些 v2.1.7-alpha 中可能导致黑屏的问题，但不保证绝对有效），请自行判断风险。

- 如果刚刷完固件就无法开机，请直接联系我，该情况需要 SAPP 救砖或者维修（z7 的 SAPP 尚未完成开发）；
- 如果刷完固件开机后正常，使用中遇到问题，可以关机、拔卡、拔电池，再插上电池、不插卡开机，进入设置关闭 `h0` 再插卡，自定义固件功能将被彻底关闭。

## 功能与设置

请使用同次构建的 ABI 8 机身固件和卡模块。进入「自定义设定 → h WonderLantern设置 → 项目声明」，可查看加载器 ABI 和卡模块版本。卡模块加载成功后，h 菜单显示完整设置。

- **h0 启用WonderLantern扩展功能** 默认关闭。无需插卡即可修改，开启后立即尝试加载卡模块，关闭后阻止新加载，已运行的扩展在下次冷启动时停用。
- **h1 取景网格类型** 可选 4×4、3×3、2×2 或关闭。显示网格还需开启 d9。
- **h2 镜头焦距显示** 可选全部取景页、仅详细参数页或关闭。
- **h3 ISO 双击** 可通过连续短按两次 ISO 按钮切换自动 ISO。
- **h4 f2设置优化** 支持主副拨盘交换，以及分配 OK 和 AF 候选点切换。在 f2 中将副选择器中央设为“OK”、副选择器设为“与多重选择器相同”即可用摇杆操作菜单。
- **h5 自定义 AF-ON** 可在照片取景时按住 AF-ON，临时从 AF-S 切换到 AF-C，或切换为中央单点对焦。松开后恢复原设置。
- **h6 宽区域 AF 侦测**让宽区域 AF（L/C1/C2）沿用照片 a4 的侦测设置。
- **h7 自定义区域AF（C1/C2）** 为照片模式增加两个可调整尺寸的宽区域 AF 预设。在 i 菜单光标移到 C1 或 C2 后长按 OK 约半秒进入调框，左右调宽、上下调高，按 OK 保存。也可以按住视频录制按钮+摇杆修改尺寸。
- **h8 新AF侦测模型** 为照片 a4 增加「脸部和眼部侦测-增强」和「鸟类侦测」，分别使用 [Z7II Extensions PR #70](https://github.com/JKWTCN/z7ii-extensions/pull/70) 的 `people_twostage` 和 v0.45.0 的 `bird_twostage`。
- **h9 5GHz Wi-Fi (US)** 开启后，相机连入其他 Wi-Fi 或启动自身热点时均支持 5 GHz。实测使用 ZRelay 传输照片时，2.4G 传输速度约 2MB/s，5G 传输速度约 3MB/s。
- **h10 星空红光模式** 将后屏切换为红色，**h11 星光视图** 提亮照片取景视图（+2EV）。两项默认关闭，可以同时使用。
- **h12 XPAN取景65:24** 开启后在后屏和取景器显示上下遮幅，照片保留原厂画幅。
- **h13 高速连拍H++** 开启后新增释放模式H++，实现 12.5fps 高速连拍，如果保存 RAW 将自动使用 12-bit RAW，切换到别的释放模式时将回到原设定。

按 **DISP** 切换取景页，可查看紧凑直方图、直方图与 Type A 电子水平仪同框或独立水平仪。后屏在支持的取景页显示电量百分比。

## 刷写步骤

刷写实验性固件可能导致数据丢失或相机永久无法启动。目前尚无经过验证的应急恢复方案，后续会开发 SAPP 救砖程序。 [风险说明](RISK_NOTICE.md)

1. 确认机身为初代尼康 Z7，当前固件为 C 3.80，且未安装付费 RAW 视频升级。
2. 准备 v2.2 配套的 `EG161080.BIN` 和 `Z7APP.BIN`，初次使用时一并准备 `Z7CONFIG.DAT`。Windows x64 用户可直接运行 `Z7_FirmwarePatch_V2.2.exe`，选择原厂 `Z_7_0380.bin` 和一个空文件夹，阅读风险提示后确认生成。工具只生成 `EG161080.BIN`，卡模块和初始配置请取自配套的 v2.2 构建。
3. 备份相机设定和卡内数据。将三个文件复制到相机格式化过的兼容存储卡根目录。升级时可保留已有的 `Z7CONFIG.DAT`。按下表核对卡上的机身固件和卡模块的 SHA-256，安全弹出存储卡。
4. 在相机关机时插卡，使用充满电的电池开机，并且**确保相机安装着尼康原厂镜头或未安装镜头，严禁安装着副厂镜头或转接环进行升级**。进入「设定菜单 → 固件版本 → 更新」。新版本号仍为 3.80。若没有「更新」项、相机提示不兼容，或确认画面显示的目标版本并非 3.80，请停止更新。
5. 确认开始更新后，保持供电并保留存储卡在机内，直至相机明确提示完成。按屏幕指示关机、取卡并重启。 [尼康原厂固件更新参考](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)
6. 重启后，如有 h0，请先开启并重新进入 h 菜单。进入「h WonderLantern设置 → 项目声明」，核对加载器为 ABI 8、卡模块为 v2.2。
7. 若正常使用时出现黑屏、死机或无法开机，可在固件写入结束后尝试移除电池和存储卡，再装回电池并无卡开机。读不到 `Z7APP.BIN` 时，加载器设计为走原厂功能路径，机身内的加载器仍会保留。

## v2.2 文件校验

| 文件 | SHA-256 |
| --- | --- |
| `EG161080.BIN` | `90220e9faf1b36a6fb09600ec4cbdac68fd765e7572526ed1a7edb7dfdf7c16c` |
| `Z7APP.BIN` | `a463af1d5919ef4df56ab5c7b42677c1bb57feaa1bf1f412460524000e586ec3` |
| `Z7CONFIG.DAT` | `e8ef7d0ad39f0081bb1c69362269f099e7b0587162cc97d62cdb92a5bd8e21e8` |

配置文件 `Z7CONFIG.DAT` 的校验值对应初始模板，保存设置后相机会重写文件。

## 从源代码构建

### Linux & WSL

在包含 `wonder-lantern-z7/` 的上层工作区根目录执行。将原厂 `Z_7_0380.bin` 放在该目录。以下命令使用工作区已有的 Conda 环境 `.linux-build/nikon`，需要 Python 3.12、Clang、LLD、Git、NumPy、Pillow、Unicorn 和项目的 Python 依赖。

构建还需要以下本地文件和源码。

- `scripts/`、`wonder-lantern-z30/` 和 `work/z7-type-a-public/z7-firmware-extensions/src/` 提供照片 AF 和字形工具。
- `repos/z7ii-extensions/` 的 Git 历史须包含 PR #70 的合并提交 `46a6929`，用于提取模型和权重。
- `work/z8-c312-type-a/modules/eg2070_031200.bi.payload.bin` 提供 Z8 C 3.12 的对焦区域尺寸表。
- `C1-C2-ref/ref1.jpg` 和 `C1-C2-ref/ref2.jpg` 提供调框提示图标。构建会校验两张原图的 SHA-256。

`--output` 必须指向尚不存在的目录。再次构建时请更换目录名。

```bash
PYTHONPATH=wonder-lantern-z7/src bash scripts/with_nikon_env.sh python -m z7_extensions build \
  --source Z_7_0380.bin --llvm-bin .linux-build/nikon/bin \
  --photo-subject-af --release-version v2.2 --evf-frame-hold --burst-hpp --wifi-ap \
  --output wonder-lantern-z7/.private/build/v2.2
```

输出目录包含配套的 `EG161080.BIN`、`Z7APP.BIN`、初始配置 `Z7CONFIG.DAT`、QEMU 用的 `loader.main.bin`、许可文件和 `build.json`。清单中的 `sha256` 和 `card_sha256` 分别对应机身固件和卡模块，`contract_id` 以 `574c5a37`（ASCII `WLZ7`）开头。 [ABI 8 构建与验证](docs/SIDELOADING.md#v22-abi-8-配对)

### Windows x64 原生构建

在上层工作区根目录打开 PowerShell，准备上述本地文件和源码。另需 `repos/z72-qemu-main/analyze/`、`repos/z7ii-extensions/extensions/plugins/custom_wide_af/icons.h`，以及仓库内 `src/z7_extensions/features/firmware_menu_badges/` 下的 `a4-eye-plus.png`、`a4-bird.png` 和 `f2-candidates.png`。

本次构建使用 Git、LLVM 23.1.5（Clang 和 LLD）和 Anaconda 的 Python 3.11.5、Pillow 10.0.1（zlib 1.2.13）。用下面的命令检查 Pillow 的压缩库。使用 zlib-ng 时，生成的图标像素相同，但压缩长度会改变卡模块的布局和 SHA-256。

```powershell
python -c "from PIL import Image, features; print(Image.__version__, features.version('zlib'))"
python -m pip install keystone-engine==0.9.2 capstone==5.0.7 unicorn==2.1.4 numpy==2.4.6
$env:PYTHONPATH = 'wonder-lantern-z7/src'
$llvm = 'C:\path\to\llvm-mingw\bin'
python -X utf8 -m z7_extensions build `
  --source Z_7_0380.bin --llvm-bin $llvm `
  --photo-subject-af --release-version v2.2 --evf-frame-hold --burst-hpp --wifi-ap `
  --output wonder-lantern-z7/.private/build/v2.2-windows
$build = 'wonder-lantern-z7/.private/build/v2.2-windows'
Get-FileHash "$build/EG161080.BIN", "$build/Z7APP.BIN", "$build/Z7CONFIG.DAT"
```

将 `$llvm` 改为包含 `clang.exe` 和 `ld.lld.exe` 的目录。打包前按上表核对三个文件的 SHA-256。

### 打包 v2.2 Windows 免安装工具

在 `wonder-lantern-z7/` 仓库根目录使用带 Tk 的 Python 3.12 x64。打包器根据 `build.json` 识别 v2.2（ABI 8），核对加载器的 SHA-256 和 CRC，再将补丁、版本信息和许可文件写入单个 EXE。运行 EXE 无需安装 Python。

```powershell
python -m pip install 'PyInstaller==6.22.3'
$env:PYTHONPATH = 'src'
python tools/package_windows.py --source ../Z_7_0380.bin --build-dir .private/build/v2.2-windows
```

默认输出为 `.private/dist/abi8/Z7_FirmwarePatch_V2.2.exe`。再次打包时用 `--output` 指定新目录。自定义构建可用 `--expected-sha256` 传入 `build.json` 中的加载器校验值。打包归档的 v2.1.7-alpha（ABI 7）时，将 `--build-dir` 改为 `.private/build/v2.1.7-alpha`，默认输出到 `.private/dist/abi7/`。

## 存储卡与模块加载

需先确认开启 h0。冷启动后，后屏电池图标首次绘制时触发 `Z7APP.BIN` 加载。相机最多尝试 32 次，间隔至少 500 毫秒。打开自定义设定分类页 h 时也会触发重试。模块未加载时，项目声明显示「未加载Z7APP.BIN」，拍摄功能沿用原厂行为。更换存储卡或卡模块后请关机再开机以加载卡模块。

关机后可用文本编辑器修改卡根目录的 `Z7CONFIG.DAT`。每行写一个 `键=值`，使用 ASCII 或 UTF-8 编码。文件缺失时，调整仅在本次会话生效。 [设置格式与默认值](docs/Z7CONFIG.md)

Z7 C 3.80 支持兼容的 XQD 和 CFexpress Type B。两种卡使用同一份模块，加载器只调用原厂文件接口读取 `A:\Z7APP.BIN`。不同卡型的兼容范围和待机唤醒仍需分别验证。尼康说明，官方更新从 C 2.10 或更早版本开始时须用 XQD。 [尼康 C 3.80 下载说明](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[English](README.en.md) · [致谢与许可](THIRD_PARTY_NOTICES.md)
