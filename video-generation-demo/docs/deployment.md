# 部署指南

## 1. 环境要求

### 最小运行环境（纯API模式，无需本地GPU）
- **操作系统**: Linux (Ubuntu 22.04) / macOS 12+ / Windows 10+
- **Python**: 3.10+
- **RAM**: 8GB+
- **存储**: 5GB (代码 + 输出缓存)
- **网络**: 可访问火山方舟 API
- **软件**: FFmpeg 6.0+

### 推荐运行环境（本地/云端GPU推理）
- **GPU**: NVIDIA RTX 3060 12GB / RTX 4070 12GB+（推荐）
- **CUDA**: 12.1+
- **RAM**: 32GB+
- **存储**: 50GB+ (模型文件约20GB)
- **软件**: Python 3.10, PyTorch 2.1 (CUDA), FFmpeg, Git

---

## 2. 部署步骤

### 2.1 安装基础依赖

**Ubuntu/Debian:**
```bash
sudo apt-get update
sudo apt-get install -y python3 python3-pip python3-venv ffmpeg git
```

**macOS:**
```bash
brew install python ffmpeg git
```

**Windows:**
```powershell
# 1. 安装Python 3.10 (从官网下载)
# 2. 安装FFmpeg (从官网下载，添加到PATH)
# 3. 安装Git (从官网下载)
```

### 2.2 创建项目目录

```powershell
cd E:\Projects  # 或您选择的目录
git clone <repo-url> ai-fashion-pipeline
cd ai-fashion-pipeline/video-generation-demo
```

### 2.3 创建虚拟环境

```powershell
python -m venv venv
venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2.4 配置API密钥

**方式一：.env 文件（推荐）**

```powershell
Copy-Item .env.example .env
notepad .env
```

填写内容：

```ini
# Seedance 1.5 Pro 视频生成
# 端点选择（实测 2026-07）：
#   - Agent Plan 套餐 Key 用 /api/plan/v3（可同时调用视频生成 + 视频理解）
#   - 标准 API Key（非 Agent Plan）用 /api/v3
JIMENG_API_KEY=sk-xxxxxxxxxxxx
JIMENG_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
SEEDANCE_MODEL=doubao-seedance-1.5-pro

# 视频理解（多模态模型）
VISION_API_KEY=sk-xxxxxxxxxxxx
VISION_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
VISION_MODEL=doubao-seed-2.0-pro
NUM_FRAMES=12
```

> **重要**：端点取决于 API Key 类型：
> - **Agent Plan 套餐 Key**：用 `/api/plan/v3`，可同时调用视频生成与视频理解（本项目实测 `doubao-seedance-1.5-pro` 图生视频可用）
> - **标准 API Key（非 Agent Plan）**：用 `/api/v3`
>
> 两者可共用同一个 API Key。当前默认配置为 `/api/plan/v3`（Agent Plan）。

**方式二：环境变量**

```powershell
$env:JIMENG_API_KEY = "sk-xxxxxxxxxxxx"
$env:JIMENG_BASE_URL = "https://ark.cn-beijing.volces.com/api/plan/v3"
$env:SEEDANCE_MODEL = "doubao-seedance-1.5-pro"

$env:VISION_API_KEY = "sk-xxxxxxxxxxxx"
$env:VISION_BASE_URL = "https://ark.cn-beijing.volces.com/api/plan/v3"
```

**方式三：直接修改配置文件**

```powershell
notepad config/settings.yaml
# 修改 api_keys 和 video_gen/vision 部分
```

### 2.5 测试安装

```powershell
# 测试Python环境
python -c "import PIL; import requests; import yaml; import dotenv; print('基础依赖 OK')"

# 测试FFmpeg
ffmpeg -version | Select-Object -First 1

# 测试API模块（需要设置密钥）
python -c "from src.api_client import create_seedance_client; print('Seedance API模块 OK')"

# 运行一次完整流程（Dry Run）
python main.py --mode full `
  --product job_data/产品图.jpg `
  --model job_data/AI模特.jpg `
  --template-video job_data/模板视频.mp4 `
  --dry-run
```

---

## 3. ComfyUI 本地/云端部署（GPU模式）

### 3.1 安装NVIDIA驱动和CUDA

```powershell
# 检查GPU
nvidia-smi
# 应显示GPU型号和CUDA版本

# 如果未安装CUDA 12.1:
# 下载: https://developer.nvidia.com/cuda-12-1-0-download-archive
# 安装后重启
```

### 3.2 安装ComfyUI

```powershell
# 在项目目录外创建ComfyUI目录
New-Item -ItemType Directory -Path E:\comfyui -Force | Out-Null
cd E:\comfyui

# 克隆ComfyUI
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI

# 创建ComfyUI环境
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 安装PyTorch (CUDA 12.1)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
```

### 3.3 安装IDM-VTON自定义节点

> **⚠️ GPU 要求**：IDM-VTON 官方要求 **NVIDIA GPU ≥16GB VRAM**，纯 CPU 不可用（SDXL 级模型 + `torch.cuda.amp.autocast`）。无 GPU 环境请跳过本节，直接使用已有换装图运行 video/shotwise 模式。

```powershell
cd E:\comfyui\ComfyUI\custom_nodes

# 克隆 IDM-VTON 节点（注意：正确仓库是 TemryL，不是 ExpMotion）
git clone https://github.com/TemryL/ComfyUI-IDM-VTON.git
cd ComfyUI-IDM-VTON
pip install -r requirements.txt

# 下载 IDM-VTON 模型（约7GB，来自 yisol/IDM-VTON）
python install.py
# 模型会下载到 ComfyUI/models/IDM-VTON/
```

> **注意**：实际节点 `class_type` 是 `IDM-VTON`（带连字符），需配套 `PipelineLoader` 节点。
> 参数名与项目内嵌模板不同（`human_img`/`garment_img`/`strength`/`num_inference_steps`），
> 需要在 ComfyUI 中搭建真实工作流后导出 JSON 覆盖 `config/workflow_idm_vton.json`。

### 3.4 下载基础模型

```powershell
cd E:\comfyui\ComfyUI\models

# 下载SD 1.5基础模型（约4GB）
curl.exe -L -o v1-5-pruned-emaonly.safetensors https://huggingface.co/runwayml/stable-diffusion-v1-5/resolve/main/v1-5-pruned-emaonly.safetensors
Move-Item v1-5-pruned-emaonly.safetensors checkpoints/

# 下载VAE（约800MB）
curl.exe -L -o vae-ft-mse-840000-ema-pruned.safetensors https://huggingface.co/stabilityai/sd-vae-ft-mse-original/resolve/main/vae-ft-mse-840000-ema-pruned.safetensors
Move-Item vae-ft-mse-840000-ema-pruned.safetensors vae/

# 确认模型路径结构
Get-ChildItem checkpoints/
Get-ChildItem vae/
Get-ChildItem custom_nodes/ComfyUI-IDM-VTON/models/
```

### 3.5 启动ComfyUI（API模式）

```powershell
cd E:\comfyui\ComfyUI
venv\Scripts\Activate.ps1

# 启动（监听所有IP，API模式）
python main.py --listen 0.0.0.0 --port 8188

# 后台运行（生产环境）
Start-Process python -ArgumentList "main.py", "--listen", "0.0.0.0", "--port", "8188" -RedirectStandardOutput comfyui.log -RedirectStandardError comfyui.log
```

### 3.6 配置工作流

1. 打开浏览器访问 `http://localhost:8188`
2. 搭建 IDM-VTON 换装工作流
3. 将产品图 `LoadImage` 节点的 image 设为 `PRODUCT_PLACEHOLDER`
4. 将模特图 `LoadImage` 节点的 image 设为 `MODEL_PLACEHOLDER`
5. 保存工作流到 `video-generation-demo/config/workflow_idm_vton.json`

### 3.7 测试ComfyUI连接

```powershell
# 在另一个终端
cd video-generation-demo
python -c @"
from src.api_client import create_comfyui_client
client = create_comfyui_client('127.0.0.1', 8188)
print(client.get('/system_stats'))
"@
```

---

## 4. Seedance 1.5 Pro 开通与权限

### 4.1 开通条件

- **账户余额 > 200 元**，或已购买 Seedance 系列资源包
- 实名认证通过

### 4.2 开通步骤

1. 登录 [火山方舟控制台](https://console.volcengine.com/ark/region:ark+cn-beijing/openManagement)
2. 找到 **视频生成** 分类下的 **doubao-seedance-1.5-pro**
3. 点击**开通**
4. 如果看到"安全体验模式"，建议**关闭**（否则可能触发限额暂停）。注意：1.5 Pro 无真人脸检测限制，适合AI模特图场景。

### 4.3 创建API Key

1. 前往 [API Key 管理](https://console.volcengine.com/ark/region:ark+cn-beijing/apikey)
2. 点击**创建 API Key**
3. 复制 Key 到 `.env` 的 `JIMENG_API_KEY` 和 `VISION_API_KEY`

> 视频生成和视频理解可以共用同一个 API Key。端点取决于 Key 类型：Agent Plan 套餐 Key 用 `/api/plan/v3`（可同时调用两者），标准 Key 用 `/api/v3`。

### 4.4 Agent Plan 套餐限制（1.5 Pro）

| 套餐 | Seedance 1.5 Pro |
|---|---|
| Small (40元/月) | ❌ 不支持 |
| Medium (200元/月) | ✅ 支持 |
| Large (500元/月) | ✅ 支持 |
| Max (1000元/月) | ✅ 支持 |

- **Medium 套餐**即可使用 1.5 Pro
- 或选择**按量后付费**（无需套餐，余额 > 200 元即可）
- 如需使用 2.0 V2V 功能，需升级到 Large 套餐并开通 Asset Service

---

## 5. 生产环境部署

> 本章节主要面向 Linux 服务器环境，示例保留 bash 语法。若你在 Windows + PowerShell 下部署生产环境，建议使用 Docker 或 Windows Service 方案。

### 5.1 systemd服务（Linux）

创建ComfyUI服务文件:
```bash
sudo tee /etc/systemd/system/comfyui.service << 'EOF'
[Unit]
Description=ComfyUI API Server
After=network.target

[Service]
Type=simple
User=ai-user
Group=ai-user
WorkingDirectory=/opt/comfyui/ComfyUI
Environment="PATH=/opt/comfyui/ComfyUI/venv/bin"
Environment="CUDA_VISIBLE_DEVICES=0"
ExecStart=/opt/comfyui/ComfyUI/venv/bin/python main.py --listen 0.0.0.0 --port 8188
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# 启动服务
sudo systemctl daemon-reload
sudo systemctl enable comfyui
sudo systemctl start comfyui

# 检查状态
sudo systemctl status comfyui
sudo journalctl -u comfyui -f
```

### 5.2 Nginx反向代理（可选）

```bash
sudo tee /etc/nginx/sites-available/comfyui << 'EOF'
server {
    listen 80;
    server_name comfyui.yourdomain.com;

    location / {
        proxy_pass http://127.0.0.1:8188;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_cache_bypass $http_upgrade;
    }
}
EOF

sudo ln -s /etc/nginx/sites-available/comfyui /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

### 5.3 Docker部署

```dockerfile
# Dockerfile
FROM nvidia/cuda:12.1.0-runtime-ubuntu22.04

WORKDIR /app

RUN apt-get update && apt-get install -y \
    python3 python3-pip ffmpeg git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "main.py"]
```

```powershell
# 构建
docker build -t ai-fashion-pipeline:v2.0 .

# 运行（需要挂载 .env 或传入环境变量）
docker run -d `
  --name ai-pipeline `
  -e JIMENG_API_KEY=$env:JIMENG_API_KEY `
  -e JIMENG_BASE_URL=$env:JIMENG_BASE_URL `
  -e VISION_API_KEY=$env:VISION_API_KEY `
  -e VISION_BASE_URL=$env:VISION_BASE_URL `
  -v ${PWD}/output:/app/output `
  ai-fashion-pipeline:v2.0 `
  python main.py --mode full `
    --product job_data/产品图.jpg `
    --model job_data/AI模特.jpg `
    --template-video job_data/模板视频.mp4

# 查看日志
docker logs -f ai-pipeline

# 停止
docker stop ai-pipeline; docker rm ai-pipeline
```

---

## 6. 监控与维护

### 6.1 日志管理

```powershell
# 查看实时日志
Get-Content output/pipeline.log -Wait

# 查看ComfyUI日志
Get-Content E:\comfyui\ComfyUI\comfyui.log -Wait
```

> **Linux 生产环境**：可使用 `logrotate` 进行日志轮转，具体配置请参考 Linux 服务器运维文档。

### 6.2 性能监控

```powershell
# GPU监控
while ($true) { nvidia-smi; Start-Sleep -Seconds 1 }

# 系统资源
Get-Process | Sort-Object WorkingSet -Descending | Select-Object -First 20

# 磁盘空间
Get-Volume

# 进程监控
Get-Process | Where-Object { $_.ProcessName -match "comfyui|python|ffmpeg" }
```

### 6.3 模型缓存管理

```powershell
# 查看模型缓存大小（单位：GB）
$size = (Get-ChildItem E:\comfyui\ComfyUI\models -Recurse | Measure-Object -Property Length -Sum).Sum
"{0:N2} GB" -f ($size / 1GB)

# 清理旧版本模型
Remove-Item E:\comfyui\ComfyUI\models\*.tmp -Recurse -ErrorAction SilentlyContinue

# 清理7天前的输出
Get-ChildItem E:\comfyui\ComfyUI\output -ErrorAction SilentlyContinue |
  Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } |
  Remove-Item -Recurse -ErrorAction SilentlyContinue
```

---

## 7. 故障排查

### 7.1 ComfyUI启动失败

```powershell
# 检查PyTorch CUDA是否可用
python -c "import torch; print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0))"

# 检查模型文件是否存在
Get-ChildItem E:\comfyui\ComfyUI\models\checkpoints\
Get-ChildItem E:\comfyui\ComfyUI\models\vae\

# 检查端口占用
Get-NetTCPConnection -LocalPort 8188
```

### 7.2 API调用失败

```powershell
# 测试ComfyUI连通性
Invoke-WebRequest -Uri http://localhost:8188/system_stats -Method GET

# 检查API密钥
$env:JIMENG_API_KEY
$env:VISION_API_KEY

# 测试Seedance API模块
python -c "from src.api_client import create_seedance_client; c=create_seedance_client(); print(c.limiter.stats)"
```

### 7.3 Seedance 1.5 Pro 任务失败

**错误：`404 Not Found`**
- 原因：端点路径拼接错误，或端点与 API Key 类型不匹配
- 解决：确认 `JIMENG_BASE_URL` 与 Key 类型匹配——Agent Plan 套餐 Key 用 `https://ark.cn-beijing.volces.com/api/plan/v3`，标准 Key 用 `https://ark.cn-beijing.volces.com/api/v3`

**错误：`400 Bad Request`**
- 原因1：JSON 格式错误或参数不 supported
- 原因2：JSON 格式错误
- 解决：检查 content 数组结构

**错误：`含有真人人脸的参考图/视频`**
- 原因：如果切换到 Seedance 2.0 会触发此限制
- 解决：使用 1.5 Pro 模型（当前默认），或通过私域虚拟人像库入库AI模特图

**错误：`401 Unauthorized`**
- 原因：API Key 无权限或已过期
- 解决：检查 Key 是否正确，确认模型已开通

**错误：`SetLimitExceeded`**
- 原因：触发了"安全体验模式"限额
- 解决：去控制台关闭安全体验模式，或升级套餐

**错误：Agent Plan Key 调用标准端点返回 401**
- 原因：Agent Plan 专属 Key 在 `/api/v3` 上无权限（实测返回 `AuthenticationError`）
- 解决：Agent Plan Key 请改用 `/api/plan/v3`（在该端点可同时调用视频生成与视频理解）。仅在持有标准 API Key（非 Agent Plan）时才用 `/api/v3`

```powershell
# 检查返回的完整响应
python -c @"
from src.api_client import create_seedance_client
c = create_seedance_client()
resp = c.get('/contents/generations/tasks/你的task_id')
print(resp)
"@
```

### 7.4 显存不足

```powershell
# 检查显存使用
nvidia-smi

# 确保ComfyUI只处理单张图片，避免批量
# 当前代码是单任务处理，无需调整并发
```

### 7.5 FFmpeg错误

```powershell
# 检查FFmpeg版本
ffmpeg -version

# 重新安装（Windows 请从官网下载安装包并更新 PATH）
# https://ffmpeg.org/download.html
```

---

## 8. 安全建议

### 8.1 API密钥管理

- **绝对不要**将API密钥提交到Git仓库
- 使用 `.env` 文件（已加入 `.gitignore`）
- 生产环境优先使用环境变量或密钥管理系统
- 定期轮换API密钥
- **如Key泄露**：立即去控制台删除并重新生成

### 8.2 网络安全

- 生产环境使用HTTPS（通过Nginx/Traefik）
- 限制ComfyUI端口仅允许内部访问（防火墙）
- 使用VPN或SSH隧道访问管理接口
- 启用API请求限流

### 8.3 数据安全

- 输入/输出目录设置适当的文件权限（`chmod 700`）
- 定期清理临时文件
- 敏感数据（如模特照片）加密存储
- 遵守数据隐私法规（GDPR/个人信息保护法）

---

## 9. 扩展阅读

- [ComfyUI官方文档](https://docs.comfyui.com/)
- [IDM-VTON论文](https://arxiv.org/abs/2403.05139)
- [火山方舟 Seedance 2.0 API 文档](https://www.volcengine.com/docs/82379/1520757)
- [火山方舟 Seedance 2.0 教程](https://www.volcengine.com/docs/82379/2291680)
- [豆包 Seed 2.0 模型](https://research.doubao.com/zh/seed2)
- [FFmpeg文档](https://ffmpeg.org/documentation.html)
- [PyTorch CUDA指南](https://pytorch.org/docs/stable/cuda.html)

---

**维护者**: AI自动化开发工程师 Demo
**最后更新**: 2026-07-06
**版本**: v2.1.0
