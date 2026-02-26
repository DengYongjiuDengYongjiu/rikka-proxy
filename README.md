# Rikka Proxy

一个轻量级的 OpenAI API 代理服务，将标准的 OpenAI Chat Completions API 转换为上游的 Responses API 格式。

## 功能特性

- **OpenAI API 兼容**: 支持标准 OpenAI Chat Completions API 格式
- **多路由支持**: 同时支持 `/`, `/v1`, `/v1/chat/completions`, `/chat/completions` 等路径
- **流式响应**: 支持 SSE (Server-Sent Events) 流式输出，可配置分块大小和延迟
- **伪数组修复**: 自动修复伪数组格式问题
- **守护进程管理**: 提供便捷的启动/停止/重启/状态查看脚本
- **环境变量配置**: 支持通过环境变量配置上游服务

## 文件说明

| 文件 | 说明 |
|------|------|
| `rikka_proxy.py` | 主程序 - Flask API 代理��务 |
| `rikka_proxyd` | 守护进程管理脚本 |

## 环境要求

- Python 3.6+
- Flask
- requests

```bash
pip install flask requests
```

## 配置

通过环境变量配置：

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `UPSTREAM_BASE` | 上游 API 基础地址 | `https://ai.td.ee/v1` |
| `UPSTREAM_KEY` | 上游 API 密钥 | 内置默认值 |
| `HOST` | 监听地址 | `127.0.0.1` |
| `PORT` | 监听端口 | `8000` |

## 使用方法

### 直接运行

```bash
# 使用默认配置
python3 rikka_proxy.py

# 自定义配置
UPSTREAM_BASE=https://api.example.com/v1 UPSTREAM_KEY=your-key python3 rikka_proxy.py
```

### 守护进程管理

```bash
# 启动服务
./rikka_proxyd start

# 停止服务
./rikka_proxyd stop

# 重启服务
./rikka_proxyd restart

# 查看状态
./rikka_proxyd status

# 查看日志
./rikka_proxyd logs
```

## API 端点

| 端点 | 方法 | 说明 |
|------|------|------|
| `/healthz` | GET | 健康检查 |
| `/v1/models` | GET | 获取模型列表 |
| `/v1/chat/completions` | POST | 聊天补全 (标准 OpenAI 格式) |
| `/` | POST | 聊天补全 (兼容 RikkaHub) |
| `/v1` | POST | 聊天补全 (兼容路径) |

## 请求示例

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-4",
    "messages": [{"role": "user", "content": "Hello!"}],
    "stream": true
  }'
```

## 流式输出配置

在 `rikka_proxy.py` 中可调整以下参数：

```python
SSE_CHUNK_CHARS = 8   # 每个 SSE 块的字符数
SSE_DELAY_MS = 15     # SSE 块之间的延迟(毫秒)
```

## 许可证

MIT License