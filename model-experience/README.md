# 模型体验

大模型一体机的「模型体验」模块：一个页面里试文本、语音（ASR/TTS）、视觉、全模态四类模型，本地文件走 OSS 给云端模型用。

后端 FastAPI，前端单页（无构建），FastAPI 静态托管。

**定位：独立实现。** 不依赖 `refact_aio` 或任何其它平台代码——后端自带 `providers/` 适配层，前端自带页面，`uv sync` + 填 Key 即可单独部署运行。

## 能力

| 模块 | 供应商 | 接口 | 说明 |
| --- | --- | --- | --- |
| 文本 | 百炼 DashScope / 火山方舟 Ark（OpenAI 兼容） | `/api/text/chat` | 系统提示词 + 创意度/多样性/最大长度，SSE 流式 |
| 语音识别 | 讯飞「语音听写」 | `/api/speech/asr` | 浏览器采集 16k PCM，WebSocket 上传识别 |
| 语音合成 | 讯飞「在线语音合成」 | `/api/speech/tts` | 音色可选，返回 mp3 |
| 视觉 | 百炼 Qwen-VL | `/api/vision/chat` | 图片问答，图片自动传 OSS（未配置则本地） |
| 全模态 | 百炼 Qwen-Omni | `/api/omni/chat` | 文字 + 图片 + 音频混合输入 |
| 文件 | 阿里云 OSS | `/api/upload` | 本地文件 → OSS URL（或本地 `/files/...` 兜底） |

## 平台功能（v0.3）

| 模块 | 说明 | 数据表 |
| --- | --- | --- |
| 账号与角色 | 注册 / 登录 / 会话 Cookie；角色 `student` / `teacher` / `admin` | `users` |
| 会话历史 | 文本对话自动落库，可打开、续聊、删除 | `conversations`、`messages` |
| 课程 | 教师建课、加课时；学生报名、标记完成 | `courses`、`lessons`、`enrollments`、`lesson_progress` |
| 训练任务 | 提交参数 → 队列 → 进度/日志（当前为模拟 worker，真实训练需接 LlamaFactory） | `training_jobs` |
| 竞赛 | 教师建赛；学生提交作品；教师评分 | `competitions`、`competition_entries` |
| 用户管理 | 管理员建账号、改角色、重置密码 | `users` |

数据都在 `data/app.db`（SQLite，已 gitignore）。首次启动会自动建管理员和一套演示课程/竞赛：

- 管理员账号：`admin`
- 初始密码：`.env` 里的 `APP_PASSWORD`（没设就是 `admin123`）

其他用户在登录页点「注册一个」即可，默认是学生角色；教师/管理员账号由管理员在「用户」页创建。

## 快速开始

```powershell
cd D:\PycharmProjects\model-experience
uv sync
Copy-Item .env.example .env      # 然后按下面填 Key
uv run uvicorn app.main:app --host 127.0.0.1 --port 8300
```

打开 http://127.0.0.1:8300 。

没填任何 Key 时也能打开：文本走**演示模式**（本地生成占位回复，验证流式与参数面板），语音会明确提示未配置，上传落到 `data/uploads/`。

## 局域网部署（给同学用）

1. `.env` 里设一个访问口令（留空则不启用登录）：

   ```
   APP_PASSWORD=你的口令
   ```

2. 放行 8300 端口（**管理员** PowerShell 执行一次即可）：

   ```powershell
   netsh advfirewall firewall add rule name="ModelExperience 8300" dir=in action=allow protocol=TCP localport=8300
   ```

   也可以直接双击运行 `run.ps1`，Windows 弹「防火墙」提示时点允许。

3. 启动：

   ```powershell
   .\run.ps1
   ```

   脚本会打印本机和局域网访问地址，例如 `http://192.168.20.18:8300`。

4. 同学浏览器打开这个地址，输入口令即可用，页面右上角/侧栏有「退出登录」。

注意：这是 HTTP 明文，只适合内网演示；要放到公网，请在前面加 HTTPS 反向代理，并改用更强的口令。

## Key 怎么申请

### 1. 百炼 DASHSCOPE_API_KEY（文本 / 视觉 / 全模态）

1. 打开 https://bailian.console.aliyun.com （阿里云账号登录）
2. 右上角头像 → **API-KEY** → 创建，复制 `sk-...`
3. 填进 `.env`：`DASHSCOPE_API_KEY=sk-...`

新用户一般有免费额度。模型列表在 `app/providers/dashscope.py` 里，按账号实际可用的模型改。当前默认：文本 `qwen-plus` / `qwen-max` / `qwen-flash` / `qwen3.7-plus` / `qwen3.8-max`，视觉 `qwen3-vl-plus` / `qwen-vl-ocr`，全模态 `qwen3-omni-flash` / `qwen3.5-omni-plus`。

### 1.5 火山方舟 ARK_API_KEY（豆包文本模型，可选）

1. 打开 https://console.volcengine.com/ark ，开通豆包模型服务
2. 左侧「API Key 管理」创建 Key，复制
3. 填进 `.env`：
   ```
   ARK_API_KEY=...
   ARK_MODELS=doubao-seed-1-6-250615
   ```
   `ARK_MODELS` 填你实际开通的模型 ID（推理接入点 `ep-xxx` 或模型名），多个用逗号分隔。

### 2. 讯飞（语音 ASR / TTS）

1. 打开 https://console.xfyun.cn ，注册/登录
2. **创建应用**，拿到 `APPID`
3. 在应用里开通 **语音听写（流式版）** 和 **在线语音合成（流式版）**；每个服务页有 `APIKey`、`APISecret`
4. 填进 `.env`：
   ```
   IFLYTEK_APPID=...
   IFLYTEK_API_KEY=...
   IFLYTEK_API_SECRET=...
   ```
5. 音色：在「在线语音合成」的控制台里试听、开通；本页默认给的是 `xiaoyan` 等常用音色，`x4_` 系列需要单独开通

讯飞新用户通常有免费额度，够课堂演示。

### 3. 阿里云 OSS（本地文件给云端模型用）

1. 创建 Bucket（推荐北京地域 `oss-cn-beijing`），权限选**私有**或公共读
2. 右上角头像 → **AccessKey 管理** → 创建 AccessKey（就是你截图那个页面），拿 `AccessKeyId` / `AccessKeySecret`
3. 填进 `.env`：
   ```
   OSS_ENDPOINT=https://oss-cn-beijing.aliyuncs.com
   OSS_ACCESS_KEY_ID=...
   OSS_ACCESS_KEY_SECRET=...
   OSS_BUCKET_NAME=你的bucket
   OSS_REGION=oss-cn-beijing
   OSS_PUBLIC_READ=1
   ```

> `OSS_PUBLIC_READ=1` 会把上传对象设成公共读，URL 可直接给模型；设 `0` 则用 1 小时有效的签名 URL（更安全）。

## 接口

| 方法 | 路径 | 入参 |
| --- | --- | --- |
| GET | `/api/config` | 返回 Key 状态、模型列表、音色列表 |
| POST | `/api/text/chat` | JSON：model / system / messages / temperature / top_p / max_tokens |
| POST | `/api/vision/chat` | multipart：question + image + model |
| POST | `/api/omni/chat` | multipart：text + image? + audio? + model |
| POST | `/api/speech/asr` | JSON：`{"audio": "<base64 PCM16 16k>"}` → `{"text": "..."}` |
| POST | `/api/speech/tts` | JSON：text / voice / speed → mp3 |
| POST | `/api/upload` | multipart：file → `{storage, key, url}` |

流式接口返回 `text/event-stream`，每行 `data: {...}`，事件有 `meta` / `delta` / `error` / `done`。

## 目录

```
app/
├── config.py            # .env → settings，提供 status()
├── main.py              # FastAPI 路由 + 静态资源
├── providers/
│   ├── dashscope.py     # 文本/视觉/全模态，未配置时演示模式
│   ├── ark.py           # 火山方舟豆包文本，未配置时演示模式
│   ├── iflytek.py       # ASR/TTS WebSocket + 签名
│   └── oss.py           # 上传、签名 URL、本地兜底
└── static/              # index.html / style.css / app.js
data/uploads/            # 本地兜底文件（git 忽略）
```

## 排错

| 现象 | 先查 |
| --- | --- |
| 文本返回"演示模式" | `.env` 没生效，确认 `DASHSCOPE_API_KEY` 已填、服务重启 |
| 语音报"未配置讯飞密钥" | 三个讯飞变量都要填，缺一个就不可用 |
| 讯飞 401/403 | 系统时间偏差过大，或 APIKey/APISecret 不对 |
| 识别没结果 | 浏览器没给麦克风权限；或录音太短 |
| 图片问答报 400 | 图片超过 12MB，或模型不支持视觉 |
| 上传后模型读不到图 | 没配 OSS，`/files/...` 只有本机可访问 |
| 全模态报错 | 百炼账号未开通 omni 模型，换 `qwen-omni-turbo` 试 |

## 安全提醒

- `.env` 别提交到 git（已在 `.gitignore`）。
- AccessKey 泄露风险高，建议用 RAM 子账号只授 OSS 权限。
- 这是课堂演示用途，没有做登录鉴权和限流，别直接暴露到公网。
