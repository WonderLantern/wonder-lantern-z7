# Wonder Lantern Z7

[English](https://github.com/WonderLantern/wonder-lantern-z7/blob/main/README.en.md)

本仓库是面向 **尼康 Z7 一代 C 3.80 固件** 的独立研究分支。用户自行提供原厂 `Z_7_0380.bin`。v2.1.7-alpha（ABI 7）构建得到机身固件 `EG161080.BIN`、卡模块 `Z7APP.BIN` 和设置记录 `Z7CONFIG.DAT`。[实现与验证](docs/SIDELOADING.md)

另外也可以尝试项目 https://github.com/tylermcm/nikon-z7-extensions

**实验性固件可能存在数据丢失、死机、失去官方质保等风险。如果您选择接受并使用了我的固件，则出现的任何问题，本人不负任何责任。** [风险说明](RISK_NOTICE.md)

## v2.1.7-alpha（ABI 7）

本版对应构建 `card-abi7-af-afc-fixed`。请配套使用同次构建的 `EG161080.BIN` 和 `Z7APP.BIN`，扩展设置保存在卡根目录的 `Z7CONFIG.DAT`（注意与先前版本不同）。机身固件 `EG161080.BIN` 的 SHA-256 为 `4b7161157af3b61d686cfcfc83556fb7764da149febec13bcb7aa3b65f026052`。

已实现的新功能

- **h WonderLantern设置** 集中提供扩展设置。项目声明页分别显示加载器 ABI 和卡模块版本。
- **h4 f2设置优化**支持主副拨盘交换，以及分配 OK 和 AF 候选点切换。先前版本的“摇杆操作菜单”已删除，可以在 f2 中将副选择器中央设为“OK”、副选择器设为“与多重选择器相同”达到同样功能。
- **h7 C1／C2**为照片模式增加两个可调整尺寸的宽区域 AF 预设，可通过 i 菜单或已分配对焦模式／AF 区域模式的快捷键加拨盘切换。
- **h8 启用新AF侦测模型**为照片 a4 增加「脸部和眼部侦测-增强」和「鸟类侦测」，分别使用 [Z7II Extensions PR #70](https://github.com/JKWTCN/z7ii-extensions/pull/70) 的 `people_twostage` 和 v0.45.0 的 `bird_twostage`。
- **h10 星空红光模式**将后屏切换为红色，**h11 星光视图**提亮照片取景暗部。两项默认关闭，可以同时使用。
- **明文设置** `Z7CONFIG.DAT`，如果某些设置导致死机，可以使用文本编辑器修改设置项

还未完成的功能

- **h9「5 GHz Wi-Fi (US)」**默认关闭。开启后在下一次无线初始化时请求美国地区配置，实际 5 GHz 连接仍待验证。
- **h12「XPAN 取景 65:24」**默认关闭。实机确认取景有 65:24 遮幅，JPEG 和 NEF 仍按原厂画幅保存，宽幅成片需后期裁切。

## v2.1（ABI 5）

当前版本主要更新与问题修复：

- **宽区域AF侦测**。（`a14`）默认关闭；开启后，宽区域 AF（L）沿用 a4 的人脸及人眼、仅人脸、动物或关闭设置。
- **自定义AF-ON功能**。（`f9`）可选「AF-S切换为AF-C」「切换为中央单点对焦」或「关」。选择中央单点后，照片取景中按住 AF-ON，AF-S 和 AF-C 均使用中央单点。松开后恢复原 AF 区域模式。
- **电子水平仪与直方图**。修复新版水平仪卡顿问题（该功能放在卡上侧载就会卡顿，新版把这个功能单独写回了固件，不太优雅但先这样了），并将直方图样式改为类似 z8 的小型直方图。

同时包含 v2.0 的全部功能：

- **更多取景网格**：（`d9`）可选 4×4（官方）、3×3 和 2×2 。
- **新版电子水平仪**：实现类似 Z8 C 3.12 的 Type A 型电子水平仪；注意在相机朝向正上/正下方时，水平仪将自动隐藏。
- **直方图与水平仪同框**：可选直方图、直方图与水平仪同框、仅水平仪三种显示设置，通过 Disp 按键切换。冷启动后恢复关机前的显示页；若同框页所需的卡模块未加载，则显示其前一页。
- **电量百分比**：在取景页的电池图标内显示电量百分比。电量在 20% 及以下时显示红色。
- **ISO AUTO 快捷切换**：（`f8`）双击 ISO 按钮可开启/关闭自动 ISO。
- **镜头焦距显示**（`d12`）适用于 PZ 和非 PZ 镜头，可选「全部取景页面」「仅详细参数页」或「关」。
- **摇杆操作菜单**（`f10`）在 MENU 菜单和照片回放中用摇杆代替方向键，按下中央等同于 OK。回放时 OK 的行为由 `f3`「OK按钮」的「播放模式」设定决定。

v2.1 功能已通过开发者的尼康 Z7 实机验证。 [实现与验证](docs/SIDELOADING.md)

## v2.1 Windows 免安装工具

`Z7_FirmwarePatch_V2.1.exe` 是面向 Windows x64 的单文件工具，双击即可运行，无需安装 Python 或 LLVM。它在本地生成 ABI 5 机身加载器 `EG161080.BIN`，可搭配 ABI 合同匹配的各版 `Z7APP.BIN`。 [从源码打包](#打包-windows-免安装工具)

1. 下载初代 Z7 C 3.80 的原厂固件 `Z_7_0380.bin`。 [尼康下载中心](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)
2. 打开工具，点击「选择文件」选中原厂固件，再点击「选择位置」指定保存目录。若目录中已有 `EG161080.BIN`，请选择其他目录。
3. 点击「生成V2.1固件」，阅读风险提示后选择「同意并生成固件」。程序会校验原厂固件的 SHA-256，并在生成的完整 EG 通过 SHA-256 和 CRC 校验后保存为 `EG161080.BIN`。

## 刷写步骤

刷写实验性固件可能导致数据丢失或相机永久无法启动。目前尚无经过验证的应急恢复方案。 [风险说明](RISK_NOTICE.md)

从 v2.0（ABI 4）升级时，须同时更新机身加载器和卡模块。已有的 `Z7MENU.DAT` 可继续使用。

1. 确认机身为初代尼康 Z7，当前固件为 C 3.80，且未安装付费 RAW 视频升级。
2. 安装 v2.1 时，用对应的免安装工具生成固件 `EG161080.BIN`，并从该版本的 GitHub Release 获取卡模块 `Z7APP.BIN`。初次使用时还需下载 `Z7MENU.DAT`。
3. 备份相机设定和卡内数据。删除之前存有的固件文件，将 `EG161080.BIN`、`Z7APP.BIN`、`Z7MENU.DAT` 复制到卡的根目录（如果已有 `Z7MENU.DAT` 则不必覆盖）。核对卡上固件文件的 SHA-256 后，安全弹出存储卡。
4. 在相机关机时插卡，使用充满电的电池开机，并且**确保相机安装着尼康原厂镜头或未安装镜头，严禁安装着副厂镜头或转接环进行升级**。进入「设定菜单 → 固件版本 → 更新」。新版本号仍为 3.80。若没有「更新」项、相机提示不兼容，或确认画面显示的目标版本并非 3.80，请停止更新。
5. 确认开始更新后，保持供电并保留存储卡在机内，直至相机明确提示完成。按屏幕指示关机、取卡并重启。 [尼康原厂固件更新参考](https://downloadcenter.nikonimglib.com/zh-cn/download/fw/558.html)
6. 重启后，检查电池百分比等功能是否正常。部分功能需在菜单中开启。
7. 若正常使用时出现黑屏、死机或无法开机，可在固件写入结束后尝试移除电池和存储卡，再装回电池并无卡开机。读不到 `Z7APP.BIN` 时，加载器设计为走原厂功能路径，机身内的加载器仍会保留。

v2.1 加载器 `EG161080.BIN`（ABI 5）及卡上模块 `Z7APP.BIN` 的参考 SHA-256：

| 文件 | SHA-256 |
| --- | --- |
| `EG161080.BIN` | `1e503de4c6b87877b1330a9c8ec56bda2d6ac23191831ae2c8d83e5064b487de` |
| `Z7APP.BIN` | `b7953687db85787e57bbadd0d5ca1db1e1433b7619ba4a6ccd9ff98fc3ff91b9` |

## 从源代码构建

### Linux & WSL

#### v2.1.7-alpha（ABI 7）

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
  --photo-subject-af --release-version v2.1.7-alpha \
  --output wonder-lantern-z7/.private/build/card-abi7-alpha
```

输出目录包含配套的 `EG161080.BIN`、`Z7APP.BIN`、初始配置 `Z7CONFIG.DAT`、QEMU 用的 `loader.main.bin`、许可文件和 `build.json`。用清单中的 `sha256` 和 `card_sha256` 分别核对机身固件和卡模块。 [ABI 7 构建与验证](docs/SIDELOADING.md#abi-7-照片对象侦测与-c1c2)

#### v2.1（ABI 5）

在 `wonder-lantern-z7/` 仓库根目录执行。需要 Python 3.10+、Clang 和 LLD。若同时构建模拟器，使用 Python 3.12+。

```bash
python -m pip install .
z7-extensions build --source /path/to/Z_7_0380.bin \
  --output .private/build/card-abi5 --no-qemu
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

产物默认写入 `.private/builds/abi5-<时间戳>/`。也可用 `-BuildDirectory` 指定新目录。目录包含加载器 `EG161080.BIN`、供 QEMU 使用的 `loader.main.bin`、卡模块 `Z7APP.BIN`、初始设置文件 `Z7MENU.DAT` 和构建清单 `build.json`。脚本会将磁盘上的加载器、MAIN 和卡模块与清单中的 SHA-256 核对。

如需同时构建 QEMU，用 `-QemuCheckout` 指向独立的 QEMU 仓库。可用 `-QemuWorkDirectory` 与 `-QemuArchive` 复用构建目录和源码归档。 [独立 QEMU 仓库](https://github.com/FenchylFeng/z7-qemu)

#### 打包 Windows 免安装工具

准备上面的 Windows 构建环境。打包器从原厂固件构建加载器，默认核对 v2.1 的参考 SHA-256，然后将加载器补丁与校验信息写入 EXE。用户运行 EXE 时自行提供原厂固件。

```powershell
.\.private\venv-windows\Scripts\python.exe -m pip install 'PyInstaller==6.22.3'
.\.private\venv-windows\Scripts\python.exe tools/package_windows.py --source 'C:\path\to\Z_7_0380.bin'
```

默认输出为 `.private/dist/abi5/Z7_FirmwarePatch_V2.1.exe`。可传入 `--llvm-bin` 指定 LLVM 的路径，用 `--output` 指定新目录。给本地构建打包时，可用 `--expected-sha256` 传入该构建的 `build.json` 中的加载器 `sha256`。

## 卡与激活

初次使用时将 `Z7APP.BIN` 和 `Z7MENU.DAT` 放在卡根目录。机身加载器在冷启动后的原厂取景电池图标首次绘制时尝试读卡。若卡尚未就绪，后续绘制可重试，总计最多 8 次，两次尝试至少间隔 500 毫秒。进入 d9 仍可手动尝试。模块通过完整性和兼容性检查后驻留 RAM，换卡或替换模块后需冷启动。缺卡、缺模块或检查失败时，Type A 水平仪仍由机身提供，卡模块的功能回退到原厂行为。

a14 宽区域 AF 侦测、d9 网格、d12 焦距、f8、f9 和 f10 的设置随卡保存在 `Z7MENU.DAT`。菜单确认后写入，下次自动装载时恢复。新卡首次沿用机身已有的网格值，a14 和三个快捷键默认关闭，焦距默认全部取景页显示。升级时保留卡上已有的 `Z7MENU.DAT`。文件缺失或损坏时使用默认值，当前会话仍可调整。

Z7 C 3.80 支持兼容的 XQD 和 CFexpress Type B。两种卡使用同一份模块，加载器只调用原厂文件接口读取 `A:\Z7APP.BIN`。不同卡型的兼容范围和待机唤醒仍需分别验证。尼康说明，官方更新从 C 2.10 或更早版本开始时须用 XQD。 [尼康 C 3.80 下载说明](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[English](README.en.md) · [致谢与许可](THIRD_PARTY_NOTICES.md)
