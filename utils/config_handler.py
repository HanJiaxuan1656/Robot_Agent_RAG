"""
yaml
k: v
"""
import json
import os

import yaml

from utils.path_tool import get_abs_path


def _load_yaml_config(config_path: str, encoding: str = "utf-8") -> dict:
    with open(config_path, "r", encoding=encoding) as f:
        return yaml.load(f, Loader=yaml.FullLoader) or {}


def _get_env_bool(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _get_env_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    try:
        return int(raw_value.strip())
    except ValueError:
        return default


def _get_env_list(name: str, default: list[str]) -> list[str]:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    stripped_value = raw_value.strip()
    if not stripped_value:
        return default

    try:
        parsed = json.loads(stripped_value)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except json.JSONDecodeError:
        pass

    return [item.strip() for item in stripped_value.split(",") if item.strip()]


def load_rag_config(config_path: str = get_abs_path("config/rag.yml"), encoding: str = "utf-8"):
    return _load_yaml_config(config_path, encoding)


def load_chroma_config(config_path: str = get_abs_path("config/chroma.yml"), encoding: str = "utf-8"):
    return _load_yaml_config(config_path, encoding)


def load_prompts_config(config_path: str = get_abs_path("config/prompts.yml"), encoding: str = "utf-8"):
    return _load_yaml_config(config_path, encoding)


def load_agent_config(config_path: str = get_abs_path("config/agent.yml"), encoding: str = "utf-8"):
    return _load_yaml_config(config_path, encoding)


def load_api_config(config_path: str = get_abs_path("config/api.yml"), encoding: str = "utf-8"):
    config = _load_yaml_config(config_path, encoding)
    mysql_conf = config.setdefault("mysql", {})

    config["host"] = os.getenv("API_HOST", str(config.get("host", "0.0.0.0")))
    config["port"] = _get_env_int("API_PORT", int(config.get("port", 8000)))
    config["api_prefix"] = os.getenv("API_PREFIX", str(config.get("api_prefix", "/api")))
    config["display_timezone"] = os.getenv(
        "DISPLAY_TIMEZONE",
        str(config.get("display_timezone", "Asia/Shanghai")),
    )
    config["cors_allow_origins"] = _get_env_list(
        "API_CORS_ALLOW_ORIGINS",
        list(config.get("cors_allow_origins", [])),
    )
    config["cors_allow_methods"] = _get_env_list(
        "API_CORS_ALLOW_METHODS",
        list(config.get("cors_allow_methods", [])),
    )
    config["cors_allow_headers"] = _get_env_list(
        "API_CORS_ALLOW_HEADERS",
        list(config.get("cors_allow_headers", [])),
    )
    config["uvicorn_log_level"] = os.getenv(
        "UVICORN_LOG_LEVEL",
        str(config.get("uvicorn_log_level", "warning")),
    )
    config["uvicorn_access_log"] = _get_env_bool(
        "UVICORN_ACCESS_LOG",
        bool(config.get("uvicorn_access_log", False)),
    )
    config["conversation_memory_rounds"] = _get_env_int(
        "CONVERSATION_MEMORY_ROUNDS",
        int(config.get("conversation_memory_rounds", 6)),
    )
    config["conversation_summary_batch_rounds"] = _get_env_int(
        "CONVERSATION_SUMMARY_BATCH_ROUNDS",
        int(config.get("conversation_summary_batch_rounds", 3)),
    )
    config["conversation_summary_max_chars"] = _get_env_int(
        "CONVERSATION_SUMMARY_MAX_CHARS",
        int(config.get("conversation_summary_max_chars", 600)),
    )
    config["auth_cookie_name"] = os.getenv(
        "AUTH_COOKIE_NAME",
        str(config.get("auth_cookie_name", "robot_agent_session")),
    )
    config["auth_cookie_secure"] = _get_env_bool(
        "AUTH_COOKIE_SECURE",
        bool(config.get("auth_cookie_secure", False)),
    )
    config["auth_cookie_samesite"] = os.getenv(
        "AUTH_COOKIE_SAMESITE",
        str(config.get("auth_cookie_samesite", "lax")),
    )
    config["auth_cookie_domain"] = os.getenv(
        "AUTH_COOKIE_DOMAIN",
        str(config.get("auth_cookie_domain", "")),
    )
    config["auth_cookie_path"] = os.getenv(
        "AUTH_COOKIE_PATH",
        str(config.get("auth_cookie_path", "/")),
    )
    config["log_rag_prompt"] = _get_env_bool(
        "LOG_RAG_PROMPT",
        bool(config.get("log_rag_prompt", False)),
    )

    mysql_conf["host"] = os.getenv("MYSQL_HOST", str(mysql_conf.get("host", "127.0.0.1")))
    mysql_conf["port"] = _get_env_int("MYSQL_PORT", int(mysql_conf.get("port", 3306)))
    mysql_conf["user"] = os.getenv("MYSQL_USER", str(mysql_conf.get("user", "robot_agent")))
    mysql_conf["password"] = os.getenv(
        "MYSQL_PASSWORD",
        str(mysql_conf.get("password", "change_me")),
    )
    mysql_conf["database"] = os.getenv(
        "MYSQL_DATABASE",
        str(mysql_conf.get("database", "robot_agent")),
    )
    mysql_conf["charset"] = os.getenv("MYSQL_CHARSET", str(mysql_conf.get("charset", "utf8mb4")))
    mysql_conf["connect_timeout"] = _get_env_int(
        "MYSQL_CONNECT_TIMEOUT",
        int(mysql_conf.get("connect_timeout", 5)),
    )
    mysql_conf["session_expire_days"] = _get_env_int(
        "SESSION_EXPIRE_DAYS",
        int(mysql_conf.get("session_expire_days", 7)),
    )
    return config


rag_conf = load_rag_config()
chroma_conf = load_chroma_config()
prompts_conf = load_prompts_config()
agent_conf = load_agent_config()
api_conf = load_api_config()


if __name__ == '__main__':
    print(rag_conf["chat_model_name"])
