"""
配置加载模块 (Config Loader)
============================
功能: 从 config/settings.yaml 加载配置，并自动将 api_keys 注入到环境变量。
依赖: PyYAML
"""

import os
import re
import logging
from pathlib import Path
from typing import Dict, Any, Optional

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

logger = logging.getLogger(__name__)


class ConfigLoader:
    """
    配置加载器。

    支持:
    - 加载 YAML 配置文件
    - 解析 ${ENV_VAR} 形式的环境变量引用
    - 将 api_keys 自动设置到环境变量（仅当环境变量为空时）
    """

    # 环境变量名映射
    KEY_ENV_MAP = {
        "jimeng": ["JIMENG_API_KEY", "ARK_API_KEY"],
        "vision": ["VISION_API_KEY", "JIMENG_API_KEY", "ARK_API_KEY", "OPENAI_API_KEY"],
    }

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = Path(config_path) if config_path else Path("config/settings.yaml")
        self.settings: Dict[str, Any] = {}

    def load(self) -> Dict[str, Any]:
        """加载配置文件。"""
        if not HAS_YAML:
            logger.warning("未安装 PyYAML，跳过配置文件加载。请执行: pip install PyYAML")
            return {}

        if not self.config_path.exists():
            logger.warning(f"配置文件不存在: {self.config_path.absolute()}")
            return {}

        with open(self.config_path, "r", encoding="utf-8") as f:
            self.settings = yaml.safe_load(f) or {}

        logger.info(f"配置文件已加载: {self.config_path}")
        return self.settings

    def apply_api_keys(self) -> None:
        """
        将 settings.yaml 中的 api_keys 应用到环境变量。

        规则:
        - 如果环境变量已存在，保留环境变量值（环境变量优先级更高）
        - 如果 settings.yaml 中写的是 ${ENV_VAR}，会尝试解析该环境变量
        - 解析后的值会写回对应环境变量
        """
        api_keys = self.settings.get("api_keys", {})
        if not api_keys:
            return

        for key_name, value in api_keys.items():
            env_names = self.KEY_ENV_MAP.get(key_name, [f"{key_name.upper()}_API_KEY"])
            resolved_value = self._resolve_value(value)

            if not resolved_value:
                continue

            for env_name in env_names:
                if not os.environ.get(env_name):
                    os.environ[env_name] = resolved_value
                    logger.info(f"已从配置文件设置环境变量: {env_name}")
                    break  # 只设置第一个为空的环境变量

    def apply_base_urls(self) -> None:
        """
        将配置文件中的 base url 相关设置应用到环境变量。
        目前仅支持 Seedance / 即梦的 base url。
        """
        video_gen = self.settings.get("video_gen", {})
        seedance_cfg = video_gen.get("seedance", {})

        # Seedance base url
        base_url = seedance_cfg.get("base_url")
        if base_url and not os.environ.get("JIMENG_BASE_URL"):
            os.environ["JIMENG_BASE_URL"] = self._resolve_value(base_url)
            logger.info("已从配置文件设置 JIMENG_BASE_URL")

        # Vision base url
        vision = self.settings.get("vision", {})
        vision_base_url = vision.get("base_url")
        if vision_base_url and not os.environ.get("VISION_BASE_URL"):
            os.environ["VISION_BASE_URL"] = self._resolve_value(vision_base_url)
            logger.info("已从配置文件设置 VISION_BASE_URL")

    def apply_all(self) -> Dict[str, Any]:
        """加载配置并应用所有环境变量设置。"""
        self.load()
        self.apply_api_keys()
        self.apply_base_urls()
        return self.settings

    @staticmethod
    def _resolve_value(value: Any) -> str:
        """解析值，支持 ${ENV_VAR} 形式。"""
        if not isinstance(value, str):
            return str(value) if value is not None else ""

        value = value.strip()
        if not value:
            return ""

        # 匹配 ${ENV_VAR}
        match = re.match(r"^\$\{([^}]+)\}$", value)
        if match:
            env_name = match.group(1)
            return os.environ.get(env_name, "")

        return value


def load_config_and_apply(config_path: Optional[str] = None) -> Dict[str, Any]:
    """便捷函数：加载配置并应用环境变量。"""
    loader = ConfigLoader(config_path)
    return loader.apply_all()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    settings = load_config_and_apply()
    print("\n加载的配置内容:")
    print(settings)
