# 暖伴看护台 Android App

这是面向局域网演示的原生 Android WebView App，默认连接：

```text
http://10.45.24.166:4180
```

## 功能

- 打开 RDK X3 / RDK 系列兼容 局域网看护页面。
- 顶部显示连接状态。
- 手动刷新。
- 修改并保存 RDK 局域网地址。
- 只允许访问 localhost、`.local` 和 RFC1918 私有 IPv4 地址。
- 不申请相机、麦克风、位置或存储权限。

## 构建

要求：

- JDK 11 或更高版本。
- Android SDK Platform 36。
- Android Build Tools 36.1.0。

在 PowerShell 中运行：

```powershell
.\build.ps1
```

输出：

```text
dist/rdk-care-lan-debug.apk
```

当前 APK 使用项目内自动生成的调试签名，仅用于开发和比赛演示。正式发布应用商店前必须更换生产签名、版本号和隐私政策。

## 使用

1. 确认 RDK 网关正在运行。
2. 手机与 RDK 连接同一 Wi‑Fi。
3. 安装 APK。
4. 若地址变化，点击 App 顶部“设置”，输入新的地址和端口。

该 App 不会让局域网网关具备公网访问能力。
