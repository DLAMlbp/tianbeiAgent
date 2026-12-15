"""配置：从 .env 文件 / 环境变量读取。"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录（agent 包的上一级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass
class Settings:
    api_key: str
    base_url: str
    model: str
    workspace: Path  # 智能体只能在这个目录里读写文件、执行命令
    context_limit: int = 64000
    compact_threshold: float = 0.75
    user_home_dir: Path = Path.home() / ".tianbei"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if 0.1 <= val <= 0.98 else default
    except ValueError:
        return default


def load_settings(workspace: str | None = None) -> Settings:
    user_dir_raw = os.getenv("TIANBEI_HOME", "").strip()
    user_home = Path(user_dir_raw).expanduser().resolve() if user_dir_raw else (Path.home() / ".tianbei")
    return Settings(
        api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        workspace=Path(workspace or os.getcwd()).resolve(),
        context_limit=_int_env("CONTEXT_LIMIT", 64000),
        compact_threshold=_float_env("COMPACT_THRESHOLD", 0.75),
        user_home_dir=user_home,
    )
