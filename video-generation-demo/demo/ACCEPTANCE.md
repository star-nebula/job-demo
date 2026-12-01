# 验收证据 · video-generation-demo 离线演示

日期：2026-12-01。任务来源：总幕僚作品集演示单（五项验收），父仓 job-demo。
口径：不真发布公网、不 push（交守器）；容器为本地实测。

- 在线演示（整仓一页两节）：https://star-nebula.github.io/job-demo/

## 五项验收

1. 一条命令起：`demo.cmd`（= `python main.py --mode demo`）。
2. 主流程可点通：Stage 1 用 Pillow 合成 `output/tryon_result.jpg`（720×1280）；Stage 2 用 ffmpeg zoompan 生成 `output/final_showcase.mp4`（6s），不调用 OutfitAnyone / 万相 / OSS。
3. 失败路径：缺 ffmpeg 或输入图时给出明确提示，不静默。
4. 物料：`demo/media/` 3 张截图 + `vidsgen-demo.mp4`(2:04)。
5. 容器：

```bash
docker build --build-arg BASE_IMAGE=docker.1ms.run/library/python:3.12-slim \
  --build-arg APT_MIRROR=mirrors.tuna.tsinghua.edu.cn -t vidsgen-demo .
docker run -d --name vid-test vidsgen-demo
# docker inspect 显示 healthy；容器内 output/final_showcase.mp4 存在（198KB）
```

## 其它

- 相关提交：`2c0509d`（--mode demo + 容器 + 物料）、`7515a2e`（.dockerignore）、`7822662`（Pages 入口）、`18ddb81`（.nojekyll + README 链接）。
