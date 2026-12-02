# RPA Browser API

基于 [CloakBrowser](https://github.com/CloakHQ/CloakBrowser) + FastAPI 构建的轻量级 RPA 浏览器自动化 API 服务。

当前已内置 **微信（WeChat）页面抓取模块**：传入公众号文章 URL，即可通过 CloakBrowser 渲染并返回**当前页面的完整 HTML、完整可见文本，以及结构化的文章字段**（标题、作者、公众号名称、发布时间、正文 HTML/纯文本、图片列表）。

后续可在 `app/providers/` 下按平台扩展更多 RPA 能力。

---

## 目录结构

```text
rpa-browser-api/
├── app/
│   ├── main.py              # FastAPI 入口、路由、健康检查、可选 API Key 鉴权
│   ├── config.py            # 环境变量配置
│   ├── browser.py           # CloakBrowser 生命周期、并发控制、自动恢复与定期回收
│   ├── schemas.py           # 请求/响应数据模型
│   └── providers/
│       └── wechat.py        # 微信页面渲染抓取与内容解析
├── tests/
│   └── test_wechat.py       # 单元测试
├── Dockerfile               # 预置 Chromium 依赖与 CloakBrowser 二进制
├── compose.yaml             # 针对 4核4G 服务器优化的 Docker Compose 配置
├── requirements.txt
├── pyproject.toml
└── .env.example
```

---

## 快速启动

### 方式一：Docker Compose 部署（推荐，适用于 4核4G Ubuntu 服务器）

```bash
cp .env.example .env
# 在 .env 中填入 CLOAKBROWSER_LICENSE_KEY（格式 cb_...）以及可选的 API_KEY、PROXY_URL

docker compose up -d --build
```
> 首次请求时会自动下载 CloakBrowser 二进制并缓存在 Docker 卷 `cloakbrowser_cache` 中，后续重启无需重复下载。

查看运行状态与日志：
```bash
docker compose ps
docker compose logs -f
```

停止服务：
```bash
docker compose down
```

### 方式二：本地虚拟环境运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

启动后可访问在线 Swagger 接口文档：`http://localhost:8000/docs`

---

## API 接口说明

### 1. 健康检查
```bash
curl http://localhost:8000/health
```

### 2. 抓取微信页面内容（POST，推荐）
```bash
curl -X POST http://localhost:8000/api/v1/wechat/fetch \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://mp.weixin.qq.com/s/你的文章ID",
    "include_raw_html": true,
    "strict_domain": true,
    "timeout_ms": 30000
  }'
```

如果配置了 `API_KEY`，请在请求头加上：
```bash
-H "X-API-Key: your-secret-key"
```
（也支持 `Authorization: Bearer your-secret-key`）

### 3. 抓取微信页面内容（GET，方便快速调试）
```bash
curl "http://localhost:8000/api/v1/wechat/fetch?url=https%3A%2F%2Fmp.weixin.qq.com%2Fs%2F你的文章ID"
```

### 响应字段示例
```json
{
  "url": "https://mp.weixin.qq.com/s/...",
  "final_url": "https://mp.weixin.qq.com/s/...",
  "status": "ok",
  "status_message": null,
  "page_title": "文章标题",
  "full_text": "当前页面渲染后的全部可见文本...",
  "raw_html": "<!DOCTYPE html>...当前页面的完整 HTML...",
  "article": {
    "title": "文章标题",
    "author": "作者",
    "account_name": "公众号名称",
    "publish_time": "2026-01-01 12:00",
    "content_html": "<div id=\"js_content\">...</div>",
    "content_text": "正文纯文本...",
    "images": ["https://mmbiz.qpic.cn/..."]
  },
  "elapsed_ms": 1820
}
```

> `status` 可能值：
> - `ok`：正常抓取到页面内容
> - `blocked`：目标站点触发了人机验证页（接口会如实返回状态与页面内容）
> - `unavailable`：文章已删除或违规不可查看

---

## 针对 4核4G 服务器的资源说明

- 默认 `MAX_CONCURRENCY=2`：限制同时打开的浏览器标签页数量，防止内存打满。
- 默认 `MAX_REQUESTS_PER_BROWSER=200`：累计处理 200 次请求且空闲时自动重启浏览器进程，避免 Chromium 长期运行内存泄漏。
- `compose.yaml` 中已配置 `shm_size: "1gb"` 与 `mem_limit: "2560m"`，兼顾稳定性与宿主机安全余量。
