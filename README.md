# Wonder Lantern Z7

本仓库是面向 **尼康 Z7 一代 C 3.80 固件** 的独立研究分支，使用和其余 WonderLantern 项目相似的侧载方案。用户自行提供原厂 `Z_7_0380.bin`。构建得到机身加载器 `EG161080.BIN`、卡模块 `Z7APP.BIN` 和设置记录 `Z7MENU.DAT`。功能逻辑、绘制、菜单资源和输入映射位于卡模块。机身 MAIN 负责加载、兼容性及完整性检查、分派与原厂回退。 [实现与验证](docs/SIDELOADING.md)

另外也可以尝试项目 https://github.com/tylermcm/nikon-z7-extensions

**实验性固件可能存在数据丢失、死机、失去官方质保等风险。如果您选择接受并使用了我的固件，则出现的任何问题，本人不负任何责任。** [风险说明](RISK_NOTICE.md)

## 当前版本 · v2.0

v2.0 的实质功能与先前 v1.6 版本相同，区别在于 v2.0 为侧载版，先前为直接将新功能写入固件。功能列表：

- **更多取景网格**：可选 4×4（官方）、3×3 和 2×2，可在自定义设定 `d9` 控制。
- **新版电子水平仪**：实现类似 Z8 C 3.12 的 Type A 型电子水平仪；注意在相机朝向正上/正下方时，水平仪将自动隐藏。
- **直方图与水平仪同框**：可选直方图、直方图与水平仪同框、仅水平仪三种显示设置，通过 Disp 按键切换。
- **电量百分比**：在取景页的电池图标内显示电量百分比。电量在 20% 及以下时显示红色。
- **ISO AUTO 快捷切换**：双击 ISO 按钮可开启/关闭自动 ISO，可在自定义设定 `f8` 开启该功能。（事实上原厂即可使用 ISO 按键+前波轮实现切换）
- **后键 AF-C 对焦**：对焦设定为 AF-S（单次对焦）时，可以使用 AF-ON 键进行 AF-C（连续对焦），可在自定义设定 `f9` 开启该功能。
- **镜头焦距显示**（`d12`）适用于 PZ 和非 PZ 镜头，可选「全部取景页面」「仅详细参数页」或「关」。
- **副选择器操作菜单**（`f10`）在 MENU 菜单和照片回放中用摇杆代替方向键，按下中央等同于 OK。回放时 OK 的行为由 `f3`「OK按钮」的「播放模式」设定决定。

v2.0 和 v1.6 功能已通过开发者的尼康 Z7 实机验证。 [实现与验证](docs/SIDELOADING.md)

## Windows 免安装工具

`Z7_FirmwarePatch_V2.0.exe` 是面向 Windows x64 的单文件工具，双击即可运行，无需安装 Python 或 LLVM。它在本地生成机身加载器 `EG161080.BIN`，可搭配 ABI 合同匹配的各版 `Z7APP.BIN`。 [从源码打包](#打包-windows-免安装工具)

1. 下载初代 Z7 C 3.80 的原厂固件 `Z_7_0380.bin`。 [尼康下载中心](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)
2. 打开工具，点击「选择文件」选中原厂固件，再点击「选择位置」指定保存目录。若目录中已有 `EG161080.BIN`，请选择其他目录。
3. 点击「生成V2.0固件」，阅读风险提示后选择「同意并生成固件」。程序会校验原厂固件的 SHA-256，并在生成的完整 EG 通过 SHA-256 和 CRC 校验后保存为 `EG161080.BIN`。

## 刷写步骤

刷写实验性固件可能导致数据丢失或相机永久无法启动。目前尚无经过验证的应急恢复方案。 [风险说明](RISK_NOTICE.md)

1. 确认机身为初代尼康 Z7，当前固件为 C 3.80，且未安装付费 RAW 视频升级。
2. 用免安装工具生成 `EG161080.BIN`，从 GitHub Release 获取 ABI 合同匹配的 `Z7APP.BIN`。初次使用时准备 `Z7MENU.DAT`。发布版加载器按下方的 SHA-256 核对，自建产物按 `build.json` 核对。
3. 备份相机设定和卡内数据。准备一张已在相机中格式化的兼容存储卡，将 `EG161080.BIN`、`Z7APP.BIN`、`Z7MENU.DAT` 复制到卡的根目录。核对卡上固件文件的 SHA-256 后，安全弹出存储卡。
4. 在相机关机时插卡，使用充满电的电池开机，并且**确保相机安装着尼康原厂镜头或未安装镜头，严禁安装着副厂镜头或转接环进行升级**。进入「设定菜单 → 固件版本 → 更新」。新版本号仍为 C 3.80。若没有「更新」项、相机提示不兼容，或确认画面显示的目标版本并非 3.80，请停止更新。
5. 确认开始更新后，保持供电并保留存储卡在机内，直至相机明确提示完成。按屏幕指示关机、取卡并重启。 [尼康原厂固件更新参考](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)
6. 重启后，检查电池百分比等功能是否正常。部分功能需在菜单中开启。
7. 若正常使用时出现黑屏、死机或无法开机，可在固件写入结束后尝试移除电池和存储卡，再装回电池并无卡开机。读不到 `Z7APP.BIN` 时，加载器设计为走原厂功能路径，机身内的加载器仍会保留。

v2.0 ABI 4 加载器 `EG161080.BIN` 的参考 SHA-256 如下。

```text
a85db4615eb5c460d495b5612eeb39ae1b4511e410a91b8bd6b2c2a80f361606
```

## 从源代码构建

### Linux & WSL

需要 Python 3.10+、Clang 和 LLD。若同时构建模拟器，使用 Python 3.12+。以下命令在本仓库根目录执行。

```bash
python -m pip install .
z7-extensions build --source /path/to/Z_7_0380.bin \
  --output .private/build/card-v20 --no-qemu
```

可用 `python patch.py` 代替 `z7-extensions`。若 Clang 和 LLD 未加入 PATH，传入 `--llvm-bin /path/to/llvm/bin`。输出包括实验 EG、QEMU 用 `loader.main.bin`、卡模块、初始设置文件和记录散列的 `build.json`。

默认仅构建固件。若要同时构建模拟器，另行克隆 [FenchylFeng/z7-qemu](https://github.com/FenchylFeng/z7-qemu)，将 `--no-qemu` 换成 `--with-qemu /path/to/z7-qemu`。可用 `--qemu-work-dir` 和 `--qemu-archive` 复用外部构建目录和上游压缩包。

发布卡模块时用 `z7-extensions module --source /path/to/Z_7_0380.bin --output .private/build/module-release`。将生成的 `Z7APP.BIN` 直接作为 Release 附件，并在发布说明中附上 `build.json` 的 `contract_sha256` 和 `card_sha256`。初装可另附初始设置文件 `Z7MENU.DAT`。单独构建加载器时可用 `loader` 子命令。

### Windows

在 64 位 Windows 上使用 PowerShell，准备 Python 3.12 或更新版本、Clang 和 LLD。下载原版固件 `Z_7_0380.bin`，在仓库根目录执行下列命令。 [尼康官网下载](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)

```powershell
.\Setup-Z7.ps1 -SourceFirmware 'C:\path\to\Z_7_0380.bin'
```

脚本在 `.private/venv-windows/` 建立虚拟环境并安装依赖。可用 `-PythonPath` 指定创建环境的解释器，或用 `-LlvmBin` 指定 Clang 和 LLD 所在目录。

产物默认写入 `.private/builds/v2.0-<时间戳>/`。也可用 `-BuildDirectory` 指定新目录。目录包含加载器 `EG161080.BIN`、供 QEMU 使用的 `loader.main.bin`、卡模块 `Z7APP.BIN`、初始设置文件 `Z7MENU.DAT` 和构建清单 `build.json`。脚本会将磁盘上的加载器、MAIN 和卡模块与清单中的 SHA-256 核对。

如需同时构建 QEMU，用 `-QemuCheckout` 指向独立的 QEMU 仓库。可用 `-QemuWorkDirectory` 与 `-QemuArchive` 复用构建目录和源码归档。 [独立 QEMU 仓库](https://github.com/FenchylFeng/z7-qemu)

#### 打包 Windows 免安装工具

准备上面的 Windows 构建环境。打包器用原厂固件直接从源码构建加载器，核对参考哈希后，将加载器补丁与校验信息写入 EXE。用户运行 EXE 时自行提供原厂固件。

```powershell
.\.private\venv-windows\Scripts\python.exe -m pip install 'PyInstaller==6.22.3'
.\.private\venv-windows\Scripts\python.exe tools/package_windows.py --source 'C:\path\to\Z_7_0380.bin'
```

默认输出为 `.private/dist/v2.0/Z7_FirmwarePatch_V2.0.exe`。可传入 `--llvm-bin` 指定 LLVM 的路径，用 `--output` 指定新目录。打包本地构建时，可用 `--expected-sha256` 指定其 `build.json` 中的 `sha256`。

## 卡与激活

初次使用时将 `Z7APP.BIN` 和 `Z7MENU.DAT` 放在卡根目录。机身加载器在冷启动后的原厂取景电池图标首次绘制时尝试读卡。若卡尚未就绪，后续绘制可重试，总计最多 8 次，两次尝试至少间隔 500 毫秒。进入 d9 仍可手动尝试。模块通过完整性和兼容性检查后驻留 RAM，换卡或替换模块后需冷启动。缺卡、缺模块或检查失败时走原厂路径。

d9 网格、d12 焦距、f8、f9 和 f10 的设置随卡保存在 `Z7MENU.DAT`。菜单确认后写入，下次自动装载时恢复。新卡首次沿用机身已有的网格值，三个快捷键默认关闭，焦距默认全部取景页显示。升级时保留卡上已有的 `Z7MENU.DAT`。文件缺失或损坏时使用默认值，当前会话仍可调整。

Z7 C 3.80 支持兼容的 XQD 和 CFexpress Type B。两种卡使用同一份模块，加载器只调用原厂文件接口读取 `A:\Z7APP.BIN`。不同卡型的兼容范围和待机唤醒仍需分别验证。尼康说明，官方更新从 C 2.10 或更早版本开始时须用 XQD。 [尼康 C 3.80 下载说明](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[English](README.en.md) · [致谢与许可](THIRD_PARTY_NOTICES.md)
