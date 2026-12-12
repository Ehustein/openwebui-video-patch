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
