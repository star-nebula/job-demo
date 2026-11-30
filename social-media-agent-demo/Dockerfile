# GlowLink 多 Agent 社媒获客系统 — 离线演示容器
# 演示用 DEMO_MODE=1（确定性 Mock LLM），不装 torch/chromadb 等重型 RAG 依赖。
# 构建: docker build -t glowlink-demo .
# 运行: docker run --rm -p 8501:8501 glowlink-demo
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DEMO_MODE=1 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

COPY requirements-demo.txt .
# 国内镜像可加速（无哈希锁定，安全）：--build-arg PIP_INDEX_URL=...
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --index-url ${PIP_INDEX_URL} --retries 10 --timeout 120 -r requirements-demo.txt

COPY . .

RUN useradd --create-home --shell /usr/sbin/nologin glowlink \
    && chown -R glowlink:glowlink /app
USER glowlink

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3).read()"

CMD ["python", "-m", "streamlit", "run", "ui/app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
