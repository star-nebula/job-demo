# 验收证据 · social-media-agent-demo（GlowLink）离线演示

日期：2026-12-01。任务来源：总幕僚作品集演示单（五项验收），父仓 job-demo。
口径：不真发布公网、不 push（交守器）；容器为本地实测。

- 在线演示（整仓一页两节）：https://star-nebula.github.io/job-demo/

## 五项验收

1. 一条命令起：`demo.cmd`（`DEMO_MODE=1`，Streamlit 端口 8601）。
2. 主流程可点通：`scripts/demo_run.py` 三轮回放 内容→社媒→销售，路由正确，RC=0。
3. 失败路径：演示态用确定性 Mock LLM（`src/agents/mock_llm.py`），不读 Key、不联网、不加载 RAG/MCP/CRM，缺依赖时有明确报错。
4. 物料：`demo/media/` 3 张截图 + `glowlink-demo.mp4`(2:23)。
5. 容器：

```bash
docker build --build-arg BASE_IMAGE=docker.1ms.run/library/python:3.12-slim -t glowlink-demo .
docker run -d --name glow-test -p 18551:8501 glowlink-demo
# docker inspect 显示 healthy；curl 127.0.0.1:18551/_stcore/health -> 200
```

## 其它

- 相关提交：`4a95525`（Mock 演示+容器+物料）、`7515a2e`（.dockerignore）、`7822662`（Pages 入口）、`18ddb81`（.nojekyll + README 链接）。
