# Open WebUI Video Patch

让 [Open WebUI](https://github.com/open-webui/open-webui) 支持把**视频**传给模型。

原版 Open WebUI 只会把图片附件转成 base64 注入对话，视频附件会被直接丢弃；
本补丁打通两条链路，使 Basalt 等具备视频理解能力的模型可以直接"看视频"：

1. **消息中的 `video_url` 内容项** → 发送前自动下载并转为 `data:video/...;base64`
2. **用户上传的视频附件** → 自动以 `video_url` 形式注入多模态消息内容

## 工作原理

补丁不替换原有代码，而是**增量注入**两段带标记的代码到
`open_webui/utils/middleware.py`：

- 在 `convert_url_images_to_base64` 之后追加一个包装函数：图片逻辑保持原样，
  只额外把 `video_url` / `input_video` 项转成 base64；
- 在消息处理流程中注入一段代码：把用户消息里的视频附件追加为 `video_url` 内容项。

所有改动都包在 `# >>> openwebui-video-patch >>>` 标记之间，方便识别和撤销。

## 使用方法

### Windows（独立安装包）

```powershell
.\install.ps1 apply     # 打补丁
.\install.ps1 status    # 查看状态
.\install.ps1 revert    # 撤销补丁
```

### 任意平台（pip / venv / 源码安装）

```bash
python patch_openwebui_video.py apply
python patch_openwebui_video.py status
python patch_openwebui_video.py revert
```

### Docker

在容器内执行（或把脚本拷进去）：

```bash
docker exec -it open-webui python patch_openwebui_video.py apply \
    --middleware /app/backend/open_webui/utils/middleware.py
docker restart open-webui
```

### 常用参数

| 参数 | 说明 |
| --- | --- |
| `--middleware PATH` | 手动指定 `middleware.py` 路径 |
| `--max-video-mb N` | 视频大小上限（默认 100，0 = 不限制） |
| `--dry-run` | 只测试补丁能否应用，不写入文件 |
| `--anchor "文本"` | 自动锚点失效时手动指定注入位置 |

打补丁后请**重启 Open WebUI**。

## 安全性

- 修改前自动创建带时间戳的备份（`middleware.py.video-patch-*`）
- 补丁内容先做语法检查，失败不写入；写入后再校验，失败自动回滚
- `revert` 从最新备份一键还原

## 兼容性

- 实测通过：**Windows 桌面整合安装包**（程序内显示版本号 `0.1.4`，2026-06 实测，搭配 Basalt 模型）
- 关于版本号：整合包显示的 `0.1.4` 是它自己的版本标识，**不等于**官方仓库 `open-webui/open-webui` 的
  GitHub Release 版本号（如 v0.14.0），请不要以版本号判断兼容性
- 本补丁依赖的是 `middleware.py` 中的 `convert_url_images_to_base64` 函数与消息处理流程，
  与具体版本无强绑定；官方版本（pip / Docker / 源码）或其他整合包，请先跑 `--dry-run` 验证，通过后再 `apply`
- 如果 `apply` 报"未找到函数/锚点"，说明你的版本代码结构有变化，
  欢迎提 issue 附上 `middleware.py` 中 `convert_url_images_to_base64` 附近的内容

## 致谢

- 原始思路来自一份手动补丁脚本（直接正则替换 `middleware.py` 中的媒体转换函数与附件注入逻辑），
  本仓库的通用化重写（自动路径检测、增量包装、dry-run / revert / 大小限制）由 Claude 整理完成。

## 注意事项

- 视频转 base64 会使请求体增大约 33%，过大的视频可能触发模型/网关的请求大小限制，
  可用 `--max-video-mb` 调节
- Open WebUI 升级后如补丁失效，`revert` 后等适配新版本再重新 `apply`
- 本补丁直接修改第三方软件源码，请自行评估风险

## License

MIT
