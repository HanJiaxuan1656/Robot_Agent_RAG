import time
from contextvars import ContextVar
from datetime import datetime
from ipaddress import ip_address
from urllib.parse import quote

import requests
from langchain_core.tools import tool
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from rag.rag_service import RagSummarizeService
from utils.config_handler import agent_conf
from utils.logger_handler import logger


rag = RagSummarizeService()
request_runtime_context: ContextVar[dict] = ContextVar("request_runtime_context", default={})
user_location_cache: dict[str, dict[str, str | float]] = {}

WEATHER_CODE_MAPPING = {
    0: "晴朗",
    1: "大体晴朗",
    2: "局部多云",
    3: "阴天",
    45: "有雾",
    48: "有雾并伴有霜冻",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "强毛毛雨",
    56: "小冻毛毛雨",
    57: "强冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "小冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "强阵雪",
    95: "雷暴",
    96: "伴有小冰雹的雷暴",
    99: "伴有强冰雹的雷暴",
}

BUILTIN_CITY_COORDINATES = {
    "beijing": {"name": "北京", "display_name": "北京, 中国", "latitude": 39.9042, "longitude": 116.4074},
    "shanghai": {"name": "上海", "display_name": "上海, 中国", "latitude": 31.2304, "longitude": 121.4737},
    "guangzhou": {"name": "广州", "display_name": "广州, 中国", "latitude": 23.1291, "longitude": 113.2644},
    "shenzhen": {"name": "深圳", "display_name": "深圳, 中国", "latitude": 22.5431, "longitude": 114.0579},
    "hangzhou": {"name": "杭州", "display_name": "杭州, 中国", "latitude": 30.2741, "longitude": 120.1551},
    "nanjing": {"name": "南京", "display_name": "南京, 中国", "latitude": 32.0603, "longitude": 118.7969},
    "chengdu": {"name": "成都", "display_name": "成都, 中国", "latitude": 30.5728, "longitude": 104.0668},
    "wuhan": {"name": "武汉", "display_name": "武汉, 中国", "latitude": 30.5928, "longitude": 114.3055},
    "chongqing": {"name": "重庆", "display_name": "重庆, 中国", "latitude": 29.5630, "longitude": 106.5516},
    "tianjin": {"name": "天津", "display_name": "天津, 中国", "latitude": 39.0842, "longitude": 117.2009},
    "xian": {"name": "西安", "display_name": "西安, 中国", "latitude": 34.3416, "longitude": 108.9398},
    "suzhou": {"name": "苏州", "display_name": "苏州, 中国", "latitude": 31.2989, "longitude": 120.5853},
    "北京": {"name": "北京", "display_name": "北京, 中国", "latitude": 39.9042, "longitude": 116.4074},
    "上海": {"name": "上海", "display_name": "上海, 中国", "latitude": 31.2304, "longitude": 121.4737},
    "广州": {"name": "广州", "display_name": "广州, 中国", "latitude": 23.1291, "longitude": 113.2644},
    "深圳": {"name": "深圳", "display_name": "深圳, 中国", "latitude": 22.5431, "longitude": 114.0579},
    "杭州": {"name": "杭州", "display_name": "杭州, 中国", "latitude": 30.2741, "longitude": 120.1551},
    "南京": {"name": "南京", "display_name": "南京, 中国", "latitude": 32.0603, "longitude": 118.7969},
    "成都": {"name": "成都", "display_name": "成都, 中国", "latitude": 30.5728, "longitude": 104.0668},
    "武汉": {"name": "武汉", "display_name": "武汉, 中国", "latitude": 30.5928, "longitude": 114.3055},
    "重庆": {"name": "重庆", "display_name": "重庆, 中国", "latitude": 29.5630, "longitude": 106.5516},
    "天津": {"name": "天津", "display_name": "天津, 中国", "latitude": 39.0842, "longitude": 117.2009},
    "西安": {"name": "西安", "display_name": "西安, 中国", "latitude": 34.3416, "longitude": 108.9398},
    "苏州": {"name": "苏州", "display_name": "苏州, 中国", "latitude": 31.2989, "longitude": 120.5853},
}


def _build_http_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(
        total=int(agent_conf.get("http_retry_total", 2)),
        connect=int(agent_conf.get("http_retry_connect", 2)),
        read=int(agent_conf.get("http_retry_read", 2)),
        backoff_factor=float(agent_conf.get("http_retry_backoff_factor", 0.6)),
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


HTTP_SESSION = _build_http_session()


def _get_request_timeout_seconds() -> float:
    return float(agent_conf.get("api_request_timeout_seconds", 10))


def _get_http_headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": str(agent_conf.get("http_user_agent", "agent-project/1.0")),
    }


def _get_location_cache_ttl_seconds() -> int:
    return int(agent_conf.get("location_cache_ttl_seconds", 1800))


def _prune_location_cache(now: float):
    expired_keys = [
        cache_key
        for cache_key, cache_entry in user_location_cache.items()
        if float(cache_entry.get("expires_at", 0.0)) <= now
    ]
    for cache_key in expired_keys:
        user_location_cache.pop(cache_key, None)


def set_request_runtime_context(context: dict):
    request_runtime_context.set(dict(context or {}))


def clear_request_runtime_context():
    request_runtime_context.set({})


def _get_request_runtime_context() -> dict:
    return request_runtime_context.get({})


def _normalize_client_ip(raw_ip: str) -> str:
    if not raw_ip:
        return ""

    normalized_ip = raw_ip.strip()
    if "," in normalized_ip:
        normalized_ip = normalized_ip.split(",", 1)[0].strip()

    if normalized_ip.startswith("::ffff:"):
        normalized_ip = normalized_ip.split("::ffff:", 1)[1].strip()

    return normalized_ip


def _is_public_ip(raw_ip: str) -> bool:
    try:
        parsed_ip = ip_address(_normalize_client_ip(raw_ip))
    except ValueError:
        return False

    return not (
        parsed_ip.is_private
        or parsed_ip.is_loopback
        or parsed_ip.is_multicast
        or parsed_ip.is_reserved
        or parsed_ip.is_unspecified
    )


def _build_location_lookup_url(url_template: str, client_ip: str) -> str:
    normalized_ip = _normalize_client_ip(client_ip)
    if "{ip}" in url_template:
        return url_template.format(ip=quote(normalized_ip, safe=""))

    normalized_url = url_template.rstrip("/")
    if normalized_url.endswith("/city"):
        return f"{normalized_url.rsplit('/city', 1)[0]}/{quote(normalized_ip, safe='')}/city/"

    return normalized_url


def _request_json(url: str, *, params: dict | None = None, timeout: float | None = None):
    response = HTTP_SESSION.get(
        url,
        params=params,
        headers=_get_http_headers(),
        timeout=timeout or _get_request_timeout_seconds(),
    )
    response.raise_for_status()
    return response.json()


def _request_text(url: str, *, params: dict | None = None, timeout: float | None = None) -> str:
    response = HTTP_SESSION.get(
        url,
        params=params,
        headers=_get_http_headers(),
        timeout=timeout or _get_request_timeout_seconds(),
    )
    response.raise_for_status()
    return response.text.strip()


def _normalize_city_key(city: str) -> str:
    return city.strip().replace("市", "").lower()


def _get_builtin_city_coordinates(city: str) -> dict[str, str | float] | None:
    normalized_city = city.strip()
    return BUILTIN_CITY_COORDINATES.get(normalized_city) or BUILTIN_CITY_COORDINATES.get(
        _normalize_city_key(normalized_city)
    )


def _extract_coordinates_from_result(city: str, result: dict) -> dict[str, str | float]:
    latitude = result.get("lat", result.get("latitude"))
    longitude = result.get("lon", result.get("longitude"))
    if latitude is None or longitude is None:
        raise KeyError(f"missing coordinates for {city}")

    display_name = result.get("display_name")
    if not display_name:
        display_parts = [
            str(result.get("name") or city).strip(),
            str(result.get("admin1") or "").strip(),
            str(result.get("country") or "").strip(),
        ]
        display_name = ", ".join(part for part in display_parts if part)

    return {
        "name": result.get("name") or city,
        "display_name": display_name or city,
        "latitude": float(latitude),
        "longitude": float(longitude),
    }


def _resolve_city_coordinates(city: str) -> dict[str, str | float]:
    geocode_url = str(
        agent_conf.get("weather_geocode_api_url", "https://nominatim.openstreetmap.org/search")
    )

    try:
        results = _request_json(
            geocode_url,
            params={
                "q": city,
                "format": "jsonv2",
                "limit": int(agent_conf.get("weather_geocode_limit", 5)),
            },
        )

        if isinstance(results, dict):
            results = results.get("results") or []

        if isinstance(results, list) and results:
            preferred_result = next(
                (
                    item
                    for item in results
                    if item.get("addresstype") in {"city", "municipality", "town", "county", "state"}
                    or item.get("feature_code") in {"PPL", "PPLA", "PPLC", "ADM1"}
                ),
                results[0],
            )
            return _extract_coordinates_from_result(city, preferred_result)
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        logger.warning("[resolve_city_coordinates]主地理编码接口调用失败，城市：%s。原因：%s", city, exc)

    fallback_url = str(
        agent_conf.get("weather_geocode_fallback_api_url", "https://geocoding-api.open-meteo.com/v1/search")
    )
    try:
        fallback_results = _request_json(
            fallback_url,
            params={
                "name": city,
                "count": int(agent_conf.get("weather_geocode_limit", 5)),
                "language": str(agent_conf.get("weather_geocode_language", "zh")),
                "format": "json",
            },
        )
        results = fallback_results.get("results") or []
        if results:
            return _extract_coordinates_from_result(city, results[0])
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        logger.warning("[resolve_city_coordinates]备用地理编码接口调用失败，城市：%s。原因：%s", city, exc)

    builtin_coordinates = _get_builtin_city_coordinates(city)
    if builtin_coordinates:
        logger.warning("[resolve_city_coordinates]使用内置城市坐标兜底，城市：%s", city)
        return builtin_coordinates

    raise ValueError(f"未找到城市 {city} 的地理坐标")


def _get_real_current_datetime() -> str:
    timezone = str(agent_conf.get("default_timezone", "Asia/Shanghai")).strip()
    time_api_base_url = str(
        agent_conf.get("current_time_api_base_url", "https://time.now/developer/api/timezone")
    ).rstrip("/")

    try:
        data = _request_json(f"{time_api_base_url}/{quote(timezone, safe='')}")
        current_datetime = str(data.get("datetime", "")).strip()
        if current_datetime:
            parsed_datetime = datetime.fromisoformat(current_datetime)
            return parsed_datetime.strftime("%Y-%m-%d %H:%M:%S")
        raise ValueError("时间接口返回的 datetime 字段无效")
    except (requests.RequestException, ValueError) as exc:
        logger.warning("[get_current_datetime]时间接口调用失败，回退到本地时间。原因：%s", exc)
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _get_real_current_month() -> str:
    return _get_real_current_datetime()[:7]


def _format_weather_response(city: str) -> str:
    location = _resolve_city_coordinates(city)
    weather_api_url = str(
        agent_conf.get("weather_api_url", "https://api.open-meteo.com/v1/forecast")
    )

    weather_data = _request_json(
        weather_api_url,
        params={
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": [
                "temperature_2m",
                "relative_humidity_2m",
                "precipitation",
                "weather_code",
                "wind_speed_10m",
            ],
            "timezone": "auto",
        },
    )

    current = weather_data.get("current") or {}
    units = weather_data.get("current_units") or {}
    if not current:
        raise ValueError("天气接口未返回 current 数据")

    weather_code = current.get("weather_code")
    weather_desc = WEATHER_CODE_MAPPING.get(weather_code, f"天气代码 {weather_code}")
    location_name = str(location.get("name") or city)
    observation_time = str(current.get("time") or "").replace("T", " ")

    return (
        f"{location_name}当前天气为{weather_desc}，"
        f"气温{current.get('temperature_2m')}{units.get('temperature_2m', '')}，"
        f"相对湿度{current.get('relative_humidity_2m')}{units.get('relative_humidity_2m', '')}，"
        f"降水量{current.get('precipitation')}{units.get('precipitation', '')}，"
        f"风速{current.get('wind_speed_10m')}{units.get('wind_speed_10m', '')}。"
        f"观测时间：{observation_time}。"
    )


@tool(description="从向量知识库检索扫地机器人相关知识并返回总结内容")
def rag_summarize(query: str) -> str:
    return rag.rag_summarize(query)


@tool(description="查询指定城市的实时天气信息")
def get_weather(city: str) -> str:
    try:
        return _format_weather_response(city)
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.warning("[get_weather]天气接口调用失败，城市：%s。原因：%s", city, exc)
        return f"暂时无法获取{city}的实时天气信息，请稍后再试。"


@tool(description="获取用户所在城市名称")
def get_user_location() -> str:
    timeout_seconds = float(agent_conf.get("location_service_timeout_seconds", 5))
    fallback_city = str(agent_conf.get("default_user_location", "北京"))
    primary_location_api_url = str(
        agent_conf.get("location_api_url", "https://ipapi.co/{ip}/city/")
    )
    fallback_location_api_url = str(agent_conf.get("location_fallback_api_url", "")).strip()
    now = time.time()
    _prune_location_cache(now)
    runtime_context = _get_request_runtime_context()
    preferred_city = str(runtime_context.get("client_city") or "").strip()
    if preferred_city:
        return preferred_city

    client_ip = _normalize_client_ip(str(runtime_context.get("client_ip") or ""))
    cache_key = client_ip or f"default:{fallback_city}"
    cached_entry = user_location_cache.get(cache_key)
    if cached_entry and float(cached_entry.get("expires_at", 0.0)) > now:
        return str(cached_entry.get("city") or fallback_city)

    if not _is_public_ip(client_ip):
        logger.info(
            "[get_user_location]未获取到有效公网 IP，使用默认城市：%s。client_ip=%s",
            fallback_city,
            client_ip or "unknown",
        )
        return fallback_city

    try:
        city = _request_text(
            _build_location_lookup_url(primary_location_api_url, client_ip),
            timeout=timeout_seconds,
        )
        resolved_city = city or fallback_city
        user_location_cache[cache_key] = {
            "city": resolved_city,
            "expires_at": now + _get_location_cache_ttl_seconds(),
        }
        return resolved_city
    except requests.RequestException as exc:
        if fallback_location_api_url:
            try:
                fallback_payload = _request_json(
                    _build_location_lookup_url(fallback_location_api_url, client_ip),
                    timeout=timeout_seconds,
                )
                city = str(fallback_payload.get("city") or "").strip()
                if city:
                    user_location_cache[cache_key] = {
                        "city": city,
                        "expires_at": now + _get_location_cache_ttl_seconds(),
                    }
                    return city
            except requests.RequestException as fallback_exc:
                logger.warning("[get_user_location]备用定位接口调用失败。原因：%s", fallback_exc)

        if cached_entry and cached_entry.get("city"):
            logger.warning(
                "[get_user_location]定位失败，继续使用缓存城市：%s。原因：%s",
                cached_entry["city"],
                exc,
            )
            return str(cached_entry["city"])

        logger.warning("[get_user_location]定位失败，使用默认城市：%s。原因：%s", fallback_city, exc)
        return fallback_city


@tool(description="获取系统当前月份，格式为 YYYY-MM")
def get_current_month() -> str:
    return _get_real_current_month()


@tool(description="获取系统当前时间，格式为 YYYY-MM-DD HH:MM:SS")
def get_current_datetime() -> str:
    return _get_real_current_datetime()
