# 打安装包

版本号只写在 `zsbt/__init__.py` 里，软件左下角、安装包文件名和系统里显示的都从那里来。`zsbt.spec` 是 Mac 和 Windows 共用的打包配置。

| | 在哪里打 | 命令 | 得到 |
|---|---|---|---|
| Mac | 自己的 Mac（是什么芯片就打出什么芯片的） | `packaging/mac.sh` | `dist/知数回测-版本-apple.dmg` 或 `-intel.dmg` |
| Windows | Windows 10、11 的 64 位 | 见 `.github/workflows/package.yml` 的「打包」 | `dist/zhishu-backtest-版本-windows-x64-setup.exe` |

第一次要先装打包工具：`uv pip install -e ".[dev,app]"`。

## 云端

- 推到 main：只在 Windows 上跑测试（`test.yml`）。
- 手动点「打包」，或打 `v` 开头的标签：先跑测试，再打包、安装、打开、导入示例包、跑出结果、截图、卸载（`package.yml`）。安装包和截图留 14 天。
- 每次推送以前，扫一遍有没有内部路径、服务器、账号、网盘信息和真实行情。

## 检查打好的软件

```
python packaging/check_app.py 软件的路径 放结果的文件夹
```

它会真的打开软件点一遍，每一步截图，最后确认没有留下进程。用的是当场编出来的示例数据。

## 签名

第一版不签名。有了证书以后，证书和密码都由本人放进钥匙串，不写进仓库，也不发给任何人。

**Mac**（要先加入 Apple Developer Program）

1. 在「钥匙串访问」里装好「Developer ID Application」证书。
2. 自己在终端里运行 `xcrun notarytool store-credentials zhishu`，按提示填 Apple 账号、团队编号和 App 专用密码。
3. `ZSBT_SIGN_ID="Developer ID Application: 名字 (团队编号)" ZSBT_NOTARY_PROFILE=zhishu packaging/mac.sh`

**Windows**：`windows.iss` 开头写了接签名工具的办法。`zhishu-backtest.exe`、`zhishu-runner.exe` 要在做安装程序以前先签。

## Windows 的几处不同

都在 `zsbt/win.py`：数据放在 `%LOCALAPPDATA%\zhishu-backtest`；同时只能开一份；缺 WebView2 时说明怎么装；跑脚本用旁边的 `zhishu-runner.exe`。

没在真的 Windows 电脑上走完一遍以前，不对外写「支持 Windows」。

## 待真机清单

云端用的是 Windows 服务器系统，下面这些它试不出来。借到电脑以后照着走，每一项都截图，结果写回这里。

- [ ] 普通家用的 Windows 11：下载安装包 → 双击 → 安装 → 从桌面图标打开 → 看例子 → 导入一个真实的数据包 → 跑出结果 → 存成文件 → 用 Excel 打开看中文
- [ ] 普通家用的 Windows 10（64 位）：同上
- [ ] 系统拦截提示：从网上下载的安装包第一次打开时，画面和按钮是不是和 `INSTALL.md` 写的一样；开着「智能应用控制」时会怎样
- [ ] 缺 WebView2 的电脑：安装时会不会自动装；断网装不上时，打开软件的提示清不清楚，「确定」能不能打开下载页
- [ ] 卸载：从「设置 → 应用」卸载，对话框写得清不清楚；选「是」以后重新安装，数据还在；选「否」以后数据文件夹没有了
- [ ] 用户名是中文、带空格的电脑：安装、打开、导入、写 Python 都正常
- [ ] 用鼠标把数据包从文件夹拖进窗口；点「打开文件夹」能定位到存好的文件
- [ ] 软件开着时再点一次图标，会提示已经打开了
- [ ] 屏幕缩放 125%、150% 和 1366×768 的小屏幕：窗口不超出屏幕，字不挤在一起
- [ ] 杀毒软件（360、电脑管家）会不会拦，提示是什么
