# AI-Playground · 模型体验与教学平台

一个**独立实现**的大模型应用项目：前端一个页面体验文本、语音、视觉、全模态四类模型；后端用 FastAPI 统一接入百炼、火山方舟、讯飞三家供应商，并提供账号权限、会话历史、课程、训练任务、竞赛与管理后台。

> 纯 Python + 原生前端，`uv sync` + 填 Key 即可单机运行；面向课堂演示与教学场景。

## 功能概览

| 模块 | 能力 |
| --- | --- |
| 文本 | 百炼 qwen 系列 + 火山方舟豆包，SSE 流式输出，系统提示词与参数（创意度/多样性/最大长度），可中断、可复制 |
| 语音 | 讯飞语音听写（浏览器采集 16k PCM）与在线语音合成（6 音色、语速、下载 mp3） |
| 视觉 | Qwen3-VL 图片问答，支持拖拽上传，图片自动上传 OSS 并生成签名 URL |
| 全模态 | Qwen3-Omni，文字 + 图片 + 音频混合输入 |
| 账号 | 注册/登录/登出，PBKDF2 密码，HMAC 签名 Cookie，学生/教师/管理员三种角色 |
| 会话 | 文本对话自动落库，可打开、续聊、删除 |
| 课程 | 教师建课/加课，学生报名/完成课时 |
| 训练 | 参数提交 → 队列 → 进度/日志（模拟 worker，接口预留真实训练接入点） |
| 竞赛 | 教师建赛，学生提交作品，教师评分 |
| 管理 | 系统健康监控（CPU/内存/磁盘/GPU/在线数/存储/服务状态）、用户管理、资源分配（Token/GPU/存储配额 + 审计日志） |

## 界面

| 登录 | 文本 |
| --- | --- |
| ![登录](docs/screenshots/login.png) | ![文本](docs/screenshots/text.png) |

| 语音 | 视觉 |
| --- | --- |
| ![语音](docs/screenshots/speech.png) | ![视觉](docs/screenshots/vision.png) |

| 课堂平台 | 课程详情（章节 + 视频） |
| --- | --- |
| ![课堂平台](docs/screenshots/courses.png) | ![课程详情](docs/screenshots/course-detail.png) |

| 健康监控（图表 + 仪表盘） | 资源分配（系统/可用/用户） |
| --- | --- |
| ![健康监控](docs/screenshots/admin-health.png) | ![资源分配](docs/screenshots/admin-resources.png) |

## 技术栈

- **后端**：Python 3.13、FastAPI、Pydantic、SQLite、httpx、oss2、websockets
- **前端**：原生 HTML/CSS/JavaScript 单页（无构建链），SSE 流式渲染，AbortController 中断
- **模型**：百炼 DashScope（OpenAI 兼容）、火山方舟 Ark（OpenAI 兼容）、讯飞 WebSocket（HMAC-SHA256 鉴权）
- **存储**：阿里云 OSS 私有桶 + 1 小时签名 URL；未配置时本地兜底

## 快速开始

```bash
# 1. 安装依赖（uv 会自动装 Python 3.13）
cd model-experience
uv sync

# 2. 配置密钥
cp .env.example .env      # Windows: Copy-Item .env.example .env
# 填入 DASHSCOPE_API_KEY / IFLYTEK_* / OSS_* / APP_PASSWORD

# 3. 启动（默认 0.0.0.0:8300）
./run.ps1                 # Windows
# 或 uv run uvicorn app.main:app --host 0.0.0.0 --port 8300
```

打开 `http://127.0.0.1:8300`。首次启动自动建库（12 张表）、创建管理员与演示课程/竞赛。

- 管理员：`admin`，密码为 `.env` 的 `APP_PASSWORD`
- 其他用户：登录页「注册一个」，默认学生角色

## 项目结构

```
model-experience/
├── app/
│   ├── main.py            # 路由：认证、模型调用、会话、课程、训练、竞赛、管理
│   ├── db.py              # SQLite 访问层（12 张表 + 迁移 + 配额/审计）
│   ├── config.py          # .env → 配置，供应商可用状态
│   ├── providers/         # 供应商适配层
│   │   ├── dashscope.py   # 百炼：文本/视觉/全模态（SSE）
│   │   ├── ark.py         # 火山方舟：豆包文本（SSE）
│   │   ├── iflytek.py     # 讯飞：ASR/TTS（WebSocket + 签名）
│   │   └── oss.py         # 阿里云 OSS：上传 + 签名 URL
│   └── static/            # index.html / app.js / style.css / login.html
├── run.ps1                # 一键启动（打印本机/局域网地址）
├── pyproject.toml / uv.lock
└── .env.example
```

## 设计要点

1. **供应商适配层**：文本/视觉/全模态走 OpenAI 兼容的 HTTP + SSE，语音走讯飞 WebSocket，差异全部收敛在 `providers/`，上层只处理统一事件。
2. **认证**：无状态签名 Cookie（uid + 密码指纹 + 过期时间），改密后旧会话自动失效；接口级角色校验，越权返回 403。
3. **会话落库**：流式生成结束后写入完整消息，避免逐 token 写库；会话按用户隔离。
4. **文件链路**：图片/音频先传 OSS 换签名 URL，解决云端模型无法访问 localhost 的问题；未配置 OSS 时降级 base64/本地。
5. **训练队列**：进程内 asyncio worker 模拟“排队 → 运行 → 进度/日志 → 完成”，接口与数据表保留，可替换为 LlamaFactory 子进程。

## 文档

- [部署与运行](docs/部署与运行.md)
- [运维与测试](docs/运维与测试.md)
- [使用手册](docs/使用手册.md)

## 已知边界

- 训练为**模拟队列**，未接真实 LlamaFactory/GPU；
- 仅 HTTP，局域网演示用途，公网需加 HTTPS 反向代理；
- 单进程 + SQLite，适合小班教学，不适合高并发生产；
- 竞赛为简化版（提交 + 评分），队伍/校审/专家指派未实现。

## License

MIT
