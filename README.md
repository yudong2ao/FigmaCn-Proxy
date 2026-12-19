# Figma 汉化代理与启动脚本

本项目基于 [Mitmproxy](https://mitmproxy.org/) 实现。主要功能为：通过本地代理拦截 Figma 客户端的英文语言包请求，**直接由本地 `zh.json` 内存零延迟返回（`HTTP 200`）**，并在后台通过 HTTP `ETag` 静默增量同步上游中文词库，同时配合透明代理工具（如 ProxyBridge）屏蔽 QUIC（UDP 443）并剥离 `Alt-Svc` 响应头，实现对 Figma 的完美、抗弱网汉化。

## 🚀 核心架构：网络层降维打击 + 本地兜底

经过多轮迭代，本项目彻底抛弃了“劫持并修改系统快捷方式参数”的传统做法，改用**透明代理/进程代理 + 本地词库直出**方案：
1. **免参数防绕过**：配合 ProxyBridge 拦截 `Figma.exe` 的 `UDP 443`（QUIC）并把 TCP 转发至 `127.0.0.1:8089`，无论通过快捷方式、双击 `.fig` 文件还是软件内“升级重启”，都不会绕过代理。
2. **本地直出与后台更新**：命中 `figma_app-*.min.en.json(.br)`（使用 `pretty_url` 兼容透明代理场景）时直接由本地 `zh.json` 内存直出，彻底摆脱 GitHub Pages 跨网段限速超时问题；后台线程每 12 小时及启动 5 秒后携带 `zh.json.etag` 检查更新（`304` 跳过，有更新校验 JSON 后原子替换）。
3. **动态上游与流式性能优化**：
   - `FigmaCn.vbs` 将监听收紧为 `127.0.0.1:8089` 并启用 `--set connection_strategy=lazy`。
   - `figma_zh_cn.py` 通过 `allow_hosts` 仅解密 `www.figma.com`（其余 CDN/S3/字体域名原生 TLS 透传），并在 `responseheaders` 中开启全流式转发（`stream = True` + `stream_large_bodies = "1m"`），消除响应体全量缓冲导致的 TTFB 延迟。
   - 未命中请求与透传连接（`server_connect`）会自动探测本地上游代理 `127.0.0.1:10808`（2 秒缓存）：在线时经上游转发，离线或访问回环地址时自动直连。
4. **自动清理旧版目录**：启动脚本 `FigmaCn.vbs` 会在每次启动时自动清理多余的 `app-xxx` 旧版本文件夹，节省 C 盘空间。

---

## 📦 快速食用指南

你可以选择直接下载打包好的**“懒人包”**（内含预先准备好的 `mitmdump.exe`，无需配置环境），或者**自行准备环境**：前往 [Mitmproxy 官网](https://mitmproxy.org/) 下载对应系统的安装包，提取其中的 `mitmdump.exe` 放入本项目的根目录下。

只要确保根目录下有 `mitmdump.exe`，就可以按照以下步骤开箱即用：

### 第一步：初次使用，生成并安装根证书 (仅需一次)
为了拦截 HTTPS 请求，你需要生成信任证书并将其安装到系统中：
1. 双击运行目录下的 `mitmdump.exe`，等待命令行出现并生成相关文件后，按 `Ctrl+C` 退出。
2. 进入 `C:\Users\你的用户名\.mitmproxy\` 文件夹，找到并双击 `mitmproxy-ca-cert.p12` 文件开始安装。
3. **【关键】** 在弹出的导入向导中，存储位置请选择 **“当前用户 (Current User)”**，点击“下一步”。（注：选择当前用户最安全且不需管理员权限，足以满足 Figma 汉化需求）。
4. 出现密码设置提示时，无需设置任何密码，直接点击“下一步”。
5. **【最关键】** 选择证书的存储区域：
   - 选择 **“将所有的证书都放入下列存储”**。
   - 点击“浏览”按钮，在弹出的窗口中严格选择 **“受信任的根证书颁发机构”**，点击“确定”。
   - 点击“下一步”。
6. 点击“完成”结束导入。如果期间有安全警告弹出（询问是否信任该证书），直接点击“是”即可完成安装。

### 第二步：配置进程代理 (以 ProxyBridge / Proxifier 等工具为例)
在你的代理工具中，添加一条专门针对 Figma 进程的规则：
- **目标进程**: `Figma.exe`
- **动作 (Action)**: 强制转发给 HTTP 代理 `127.0.0.1:8089`。

### 第三步：运行启动器 `FigmaCn.vbs`
- 双击运行根目录下的 `FigmaCn.vbs`。
- **它的作用极简且纯粹**：
  1. 在后台静默拉起 `mitmdump`（监听在 `8089` 端口，并挂载汉化拦截脚本 `figma_zh_cn.py`）。
  2. 自动清理多余的 Figma 更新垃圾。
  3. 脚本执行完毕后**立即退出，实现 0 内存驻留**。

### 💡 进阶使用：开机自启、系统代理/TUN 共存与常见问题
- **开机自启 (推荐)**：建议为 `FigmaCn.vbs` 创建一个快捷方式，并将其放入 Windows 的“启动”文件夹（`Win+R` 输入 `shell:startup`）。这样每次开机都会自动在后台备好翻译服务并顺手清理垃圾。
- **手动关闭服务**：打开 Windows 任务管理器，结束 `mitmdump.exe` 进程，或者在命令提示符中执行：`taskkill /f /im mitmdump.exe`。
- **与代理客户端系统代理 / TUN 模式共存（以 Throne / sing-box 为例）**：
  当开启 Windows 系统代理（如 `127.0.0.1:10808`）时，Electron 内核的 `Figma.exe` 会直接连接 `127.0.0.1:10808`，而 ProxyBridge 默认不劫持 `Localhost` 回环流量，导致绕过 `mitmdump`。此时无需开启 `LocalhostViaProxy`，推荐在 Throne 中按以下方式分流（其他软件不经过 `mitmdump`，且与 `mitmdump` 动态上游天然无环路）：
  1. 在 `Default` 分组新增本地 `HTTP` 节点（如 `Figma_Cn`）：地址 `127.0.0.1`，端口 `8089`，无需鉴权（**不要**设为当前活动主节点）。
  2. 在当前路由配置（如 `Auto Web`）中保持 DNS 劫持规则（`hidns`）在最顶部第 `0` 条，在其后（第 `1` 条）新增规则：`process_name` 为 `Figma.exe`、`network` 为 `tcp`、`domain` 为 `www.figma.com`，出站指向 `Figma_Cn`。
     - *说明*：限定 `tcp` 可避免在 TUN 模式下误吞 UDP DNS 查询，`UDP 443` 仍由 ProxyBridge 与 Throne 的 QUIC 拦截规则双重封禁；限定 `www.figma.com` 可让其余 CDN/S3 资源一跳直出。
  3. **TUN 模式 DNS 提示**：若开启 TUN 后出现全机断网，请检查 `Direct DNS` 是否为 `localhost`（开启 `strict_route` 时易引发 DNS 死锁），建议改为 `223.5.5.5` 或 `119.29.29.29`。
  4. **切换路由配置时**：若切换到其他路由配置（如 `All Proxy`、`Bypass China`），需同步添加上述 `FigmaCn` 规则；开启系统代理时需确保 `mitmdump`（`8089`）在运行。
- **链路已通但重启仍显示英文（磁盘强缓存）**：
  若此前曾绕过 `mitmdump` 下载过英文语言包，Chromium 会将其强缓存在 `%APPDATA%\Figma\DesktopProfile\v*\Cache` 中。可先按 `Ctrl + Shift + R` 硬刷新，或**完全退出 Figma 后仅删除该 `Cache` 目录**（勿盲目点击 `Reset Figma and Restart`，以免清除登录态和本地偏好）。

---

## 🙏 致谢
感谢 [kailous](https://github.com/kailous) 提供的 Figma 汉化语言包。
