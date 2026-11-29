# Wonder Lantern Z7

尼康 Z7 C 3.80 的 V1.6 侧载实验版。扩展包含 3×3／2×2 取景网格、直方图与水平仪同框、Type A 水平仪、电量百分比、焦距显示、f8 连按 ISO、f9 AF-ON 临时 AF-C，以及 f10 摇杆控制 MENU 和照片回放。回放里四向键映射到原厂方向键，摇杆中央沿用原厂处理。

用户自行提供原厂 `Z_7_0380.bin`。构建得到机身加载器 `EG161080.BIN` 和签名卡模块 `Z7APP.BIN`。功能逻辑、绘制、菜单资源和输入映射位于卡模块。机身 MAIN 包含加载、鉴权、分派与原厂回退入口。这个侧载版本目前是实验产物，刷写、真卡加载与实体照片翻页待实机验证。 [风险说明](RISK_NOTICE.md) · [实现与验证](docs/DISPLAY_V4.md)

## 构建

需要 Python 3.10+、Clang、LLD 和 OpenSSL。若同时构建模拟器，使用 Python 3.12+。以下命令在本仓库根目录执行。签名密钥只需生成一次。

```bash
python -m pip install ./z7-firmware-extensions
z7-extensions keygen --key .private/keys/z7.pem --public-key .private/keys/z7.pub.pem
z7-extensions build --source /path/to/Z_7_0380.bin --key .private/keys/z7.pem \
  --output .private/build/card-v16 --no-qemu
```

可用 `python z7-firmware-extensions/patch.py` 代替 `z7-extensions`。若 Clang 和 LLD 未加入 PATH，传入 `--llvm-bin /path/to/llvm/bin`。输出包括实验 EG、QEMU 用 `loader.main.bin`、卡模块和记录散列的 `build.json`。

默认仅构建固件。若要同时构建模拟器，另行克隆 [FenchylFeng/z7-qemu](https://github.com/FenchylFeng/z7-qemu)，将 `--no-qemu` 换成 `--with-qemu /path/to/z7-qemu`。可用 `--qemu-work-dir` 和 `--qemu-archive` 复用外部构建目录和上游压缩包。

保持签名密钥和加载器 ABI 兼容时，使用 `module` 子命令生成新的 `Z7APP.BIN`。新输出的 `contract_sha256` 应与已安装的加载器一致。机身分派入口、状态布局或签名密钥改变时应重新构建整套产物。

## 卡与激活

当前加载器在每次冷启动后首次进入「自定义设定菜单 → d 拍摄/显示 → d9 取景网格显示」时尝试读取卡根目录的 `Z7APP.BIN`。通过鉴权后，扩展在本次会话内驻留 RAM。更换或移除卡模块需要冷启动。缺卡、缺文件和无效模块均走原厂路径，机身里的加载器仍然存在。

Z7 C 3.80 支持兼容的 XQD 和 CFexpress Type B。两种卡使用同一份模块，加载器只调用原厂文件接口读取 `A:\Z7APP.BIN`。物理卡的挂载、冷启动和待机唤醒需分别验证。尼康说明，官方更新从 C 2.10 或更早版本开始时须用 XQD。 [尼康 C 3.80 下载说明](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[English](README.en.md) · [致谢与许可](z7-firmware-extensions/THIRD_PARTY_NOTICES.md)
