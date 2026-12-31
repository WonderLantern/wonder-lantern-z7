# 致谢与许可

侧载分工参考 [Wonder Lantern Z5](https://github.com/WonderLantern/wonder-lantern-z5)。本项目的 Z7 网格研究承接 [tylermcm 的研究](https://github.com/tylermcm/WonderLanternZ7)，向其与所有原项目贡献者致谢。Type A 的布局参考原厂 Z8 显示。

星光视图的曲线和照片取景数据布局参考 [tylermcm 的初代 Z7 研究](https://github.com/tylermcm/nikon-z7-extensions/blob/510c6a56f134f5fe7e524d4eed0c5f38fc2696b0/z7-native-modules/plugins/lv_boost.h)。红光输出参考 [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30) 的 LCD Gamma 方案。Z7 的过滤器和分派接入在本项目中独立实现。

[项目 MIT 许可](LICENSE)及[继承代码的 MIT 许可](licenses/Firmware-Extensions-MIT.txt)保留原有版权署名。带 `LicenseRef-Wonder-Lantern-Community` 标识的网格与设置研究代码适用随附的 [Wonder Lantern Community License](licenses/Wonder-Lantern.txt)。依赖适用各自的许可证。

用户自行提供 Nikon 原厂固件。项目许可证仅适用于相应项目代码。

照片对象侦测和 C1／C2 模式图标复用 JKWTCN 的 Z7II Extensions 代码、模型和图标。 [Z7II Extensions MIT 许可](licenses/Z7II-Extensions-MIT.txt)

5 GHz 热点实验的 ARM926 共享内存与无线配置顺序参考 JKWTCN 的 Z7II Extensions，初代 Z7 的信道查询和原厂回退由本项目实现。 [Z7II Extensions MIT 许可](licenses/Z7II-Extensions-MIT.txt)

i 菜单构建时调用 [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30) 的字形读取与光栅化工具（MIT 及 Wonder Lantern Community License），从用户提供的 Z7 固件生成文字掩模。

### 简体中文字形

「鸟」「识」「扩」「展」使用 Wonder Lantern Z30 转换的 Noto Sans CJK SC Regular 2.004 字形轮廓。
原字体版权 © 2014–2021 Adobe，保留字体名称为 Source。
四字的修改轮廓适用 [SIL Open Font License 1.1](licenses/OFL-Noto-CJK.txt)。

后屏帧保持的 LCD 寄存器、快门状态和地址映射检查参考 [tylermcm 的 Z7 截图研究](https://github.com/tylermcm/nikon-z7-extensions/blob/510c6a56f134f5fe7e524d4eed0c5f38fc2696b0/z7-native-modules/plugins/screenshot.h)。显示分派、暂存和恢复逻辑由本项目实现。

Open Gate 诊断模块的窗口检查、接收器、ISP 和 AVC 裁剪转换改编自 JKWTCN 的 [Z7II Extensions movie_open_gate](https://github.com/JKWTCN/z7ii-extensions/tree/9aaa0af/extensions/plugins/movie_open_gate)，保留 [MIT 许可](licenses/Z7II-Extensions-MIT.txt)。

像素位移使用 [初代 Z7 参考项目](https://github.com/tylermcm/nikon-z7-extensions/tree/510c6a56f134f5fe7e524d4eed0c5f38fc2696b0/z7-native-modules/plugins) 的 pixel_cal_lk.h，拍摄时序与遥测判定改编自 pixel_series_test.h 和 vr_move_test.h。自动标定参考 [JKWTCN 的 Z7II Extensions](https://github.com/JKWTCN/z7ii-extensions/tree/9aaa0af/extensions/plugins/pixel_shift)。两者的 MIT 许可及版权声明相同，见 [MIT 许可](licenses/Z7II-Extensions-MIT.txt)。Drizzle 参考 Wonder Lantern Z5 的设计说明独立实现。

已移除的旧版 h12 取景遮幅改编自 JKWTCN 的 [Z7II Extensions photo_xpan](https://github.com/JKWTCN/z7ii-extensions/tree/9aaa0af/extensions/plugins/photo_xpan)。[MIT 许可及版权声明](licenses/Z7II-Extensions-MIT.txt) 绘制时机与图形锁调用参考 [tylermcm 的初代 Z7 界面绘制研究](https://github.com/tylermcm/nikon-z7-extensions/blob/510c6a56f134f5fe7e524d4eed0c5f38fc2696b0/notes/SPLASH.md)。
