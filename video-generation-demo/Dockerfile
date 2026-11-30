# AI 电商换装视频生成 — 离线演示容器
# 演示用 --mode demo：不调用 OutfitAnyone / 万相 / OSS，用本地图片 + ffmpeg 产出演示视频。
# 构建: docker build -t vidsgen-demo .
# 运行: docker run --rm vidsgen-demo            （跑完保留容器，健康检查看产物）
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 演示视频合成需要 ffmpeg（系统包，换国内 apt 源加速）
ARG APT_MIRROR=deb.debian.org
RUN if [ "$APT_MIRROR" != "deb.debian.org" ]; then \
      sed -i "s|deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list.d/debian.sources 2>/dev/null || \
      sed -i "s|deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list 2>/dev/null; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --index-url ${PIP_INDEX_URL} --retries 10 --timeout 120 -r requirements.txt

COPY . .

RUN useradd --create-home --shell /usr/sbin/nologin vidsgen \
    && mkdir -p /app/output && chown -R vidsgen:vidsgen /app
USER vidsgen

# 跑一次离线演示，产出 output/final_showcase.mp4；随后保活以便健康检查读取产物
HEALTHCHECK --interval=20s --timeout=5s --start-period=30s --retries=3 \
  CMD test -f output/final_showcase.mp4 || exit 1

CMD ["sh", "-c", "python main.py --mode demo && echo '[demo] done, output/final_showcase.mp4 ready' && tail -f /dev/null"]
