"""
这个文件是整个后端 API 的入口。

可以把它理解成三部分：
1. 数据模型：定义接口收什么、回什么。
2. 工具函数：处理登录校验、会话查找、历史消息拼接等公共逻辑。
3. 路由接口：真正给前端调用的 HTTP API。

一条聊天请求的大致流程是：
前端发请求 -> FastAPI 收到请求 -> 校验登录 -> 找到会话 ->
保存用户消息 -> 读取历史消息 -> 调用 Agent -> 保存回答 -> 返回结果。
"""

import json
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import uvicorn
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent.react_agent import ReactAgent
from agent.tools.agent_tools import clear_request_runtime_context, set_request_runtime_context
from services.mysql_store import MysqlStore
from utils.config_handler import api_conf


class AuthRequest(BaseModel):
    """注册/登录接口的请求体。"""

    username: str = Field(..., min_length=3, max_length=64) #...必填
    password: str = Field(..., min_length=6, max_length=128)


class UserResponse(BaseModel):
    """返回给前端的用户基本信息。"""

    id: int
    username: str


class AuthResponse(BaseModel):
    """登录/注册成功后的返回结构。"""

    token: str
    expires_at: str
    user: UserResponse


class ConversationCreateRequest(BaseModel):
    """创建会话时前端可选传入的标题。"""

    title: str | None = Field(default=None, max_length=255)


class ConversationResponse(BaseModel):
    """左侧会话列表中一条会话的结构。"""

    id: int
    title: str
    preview: str
    created_at: str
    updated_at: str


class MessageResponse(BaseModel):
    """聊天窗口中一条消息的结构。"""

    id: int
    role: str
    content: str
    # noinspection PyDataclass
    thinking: list[str] = Field(default_factory= list)
    created_at: str


class ChatRequest(BaseModel):
    """
    聊天接口请求体。

    - query: 当前用户输入的问题
    - include_thinking: 是否返回思考过程
    - conversation_id: 当前聊天属于哪一个会话
    """

    query: str = Field(..., min_length=1, max_length=4000)
    include_thinking: bool = Field(default=True)
    conversation_id: int | None = Field(default=None)
    client_city: str | None = Field(default=None, max_length=64)

    model_config = {
        "json_schema_extra": {
            "example": {
                "query": "现在几点",
                "include_thinking": True,
                "conversation_id": 1,
                "client_city": "北京",
            }
        }
    }


class ChatResponse(BaseModel):
    """普通聊天接口的返回结构。"""

    conversation_id: int
    answer: str
    # noinspection PyDataclass
    thinking: list[str] = Field(default_factory=list)


@lru_cache(maxsize=1)
def get_agent() -> ReactAgent:
    """
    获取 Agent 单例。

    用 lru_cache 是为了整个进程里只初始化一次 Agent，
    避免每个请求都重新创建模型和工具。
    """

    return ReactAgent()


@lru_cache(maxsize=1)
def get_store() -> MysqlStore:
    """
    获取数据库访问层单例。

    这里封装了用户、会话、消息、session 等 MySQL 操作。
    """

    return MysqlStore()


def build_conversation_title(query: str) -> str:
    """根据用户问题自动生成一个较短的会话标题。"""

    compact = " ".join(query.strip().split())
    if not compact:
        return MysqlStore.DEFAULT_CONVERSATION_TITLE

    while compact and compact[-1] in "。！？!?.,，、；;：:":
        compact = compact[:-1].rstrip()

    if not compact:
        return MysqlStore.DEFAULT_CONVERSATION_TITLE

    return compact[:30]


def build_history_messages(user_id: int, conversation_id: int) -> list[dict[str, str]]:
    """
    读取当前会话历史，并整理成 Agent 可直接使用的消息格式。

    这里会把更早的历史压成一段缓存摘要，只把最近几轮对话继续原样带给模型，
    避免每次请求都重复读取和总结整段历史。
    """
    store = get_store()
    conversation = require_conversation(user_id, conversation_id)
    cached_summary = str(conversation.get("summary_text") or "").strip()
    summary_message_id = conversation.get("summary_message_id")
    unsummarized_messages = store.list_messages_after_id(user_id, conversation_id, summary_message_id)
    summary_messages, retained_messages = get_agent().split_history_messages(unsummarized_messages)

    if summary_messages:
        cached_summary = get_agent().summarize_history(cached_summary, summary_messages)
        store.update_conversation_summary(
            user_id=user_id,
            conversation_id=conversation_id,
            summary_text=cached_summary,
            summary_message_id=int(summary_messages[-1]["id"]),
        )

    prepared_messages: list[dict[str, str]] = []
    summary_message = get_agent().build_summary_message(cached_summary)
    if summary_message:
        prepared_messages.append(summary_message)

    for message in retained_messages:
        role = str(message.get("role", "")).strip()
        if role not in {"user", "assistant"}:
            continue

        content = str(message.get("content", "")).strip()
        if not content:
            continue

        prepared_messages.append(
            {
                "role": role,
                "content": content,
            }
        )

    return prepared_messages


def build_local_url(path: str) -> str:
    """
    把相对路径拼成浏览器可直接访问的完整本地地址。

    例如把 /api/health 变成 http://127.0.0.1:8000/api/health
    """

    host = str(api_conf["host"]).strip() or "127.0.0.1"
    if host in {"0.0.0.0", "::"}:
        host = "127.0.0.1"

    normalized_path = path if path.startswith("/") else f"/{path}"
    return f"http://{host}:{int(api_conf['port'])}{normalized_path}"


def print_startup_summary():
    """服务启动后，在控制台打印几个最常用的访问地址。"""

    api_health_path = f"{api_conf['api_prefix']}/health"
    print("\n智能扫地机器人客服服务已启动", flush=True)
    print(f"API 健康检查: {build_local_url(api_health_path)}", flush=True)
    if frontend_dir.exists():
        print(f"前端页面: {build_local_url('/web/')}", flush=True)
    print(f"接口文档: {build_local_url('/docs')}\n", flush=True)


def get_auth_cookie_options() -> dict:
    return {
        "key": str(api_conf.get("auth_cookie_name", "robot_agent_session")),
        "httponly": True,
        "secure": bool(api_conf.get("auth_cookie_secure", False)),
        "samesite": str(api_conf.get("auth_cookie_samesite", "lax")).lower(),
        "path": str(api_conf.get("auth_cookie_path", "/")),
        "domain": str(api_conf.get("auth_cookie_domain", "")).strip() or None,
    }


def set_auth_cookie(response: Response, token: str):
    cookie_options = get_auth_cookie_options()
    max_age = int(api_conf.get("mysql", {}).get("session_expire_days", 7)) * 24 * 60 * 60
    response.set_cookie(
        value=token,
        max_age=max_age,
        expires=max_age,
        **cookie_options,
    )


def clear_auth_cookie(response: Response):
    cookie_options = get_auth_cookie_options()
    response.delete_cookie(
        key=cookie_options["key"],
        path=cookie_options["path"],
        domain=cookie_options["domain"],
    )


def extract_token(authorization: str | None, cookie_token: str | None = None) -> str:
    """
    优先从请求头 Authorization 中取出 Bearer Token，
    浏览器同源访问时也支持直接使用 HttpOnly Cookie。

    正常格式一般是：
    Authorization: Bearer xxxxx
    """

    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="认证信息格式无效。",
            )
        return token.strip()

    if cookie_token:
        return cookie_token.strip()

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="未登录或登录已失效。",
    )


def resolve_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "").strip()
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip

    if request.client and request.client.host:
        return request.client.host

    return ""


def build_request_runtime_context(
    request: Request,
    current_user: dict,
    payload: ChatRequest,
    conversation_id: int,
) -> dict:
    return {
        "user_id": current_user["id"],
        "conversation_id": conversation_id,
        "client_ip": resolve_client_ip(request),
        "client_city": str(payload.client_city or "").strip(),
    }


def get_current_user(
    authorization: str | None = Header(default=None),
    cookie_token: str | None = Cookie(
        default=None,
        alias=str(api_conf.get("auth_cookie_name", "robot_agent_session")),
    ),
) -> dict:
    """
    根据 token 找到当前登录用户。

    这个函数通常配合 Depends(...) 使用，
    让接口自动完成登录校验。
    """

    token = extract_token(authorization, cookie_token)
    user = get_store().get_user_by_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态已过期，请重新登录。",
        )
    return user


def require_conversation(user_id: int, conversation_id: int) -> dict:
    """确保这个会话存在，并且确实属于当前用户。"""

    conversation = get_store().get_conversation(user_id, conversation_id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="会话不存在。",
        )
    return conversation


def ensure_conversation(user_id: int, request: ChatRequest) -> dict:
    """
    确保本次聊天一定能拿到一个合法会话。

    - 前端传了 conversation_id：继续原来的会话
    - 没传：自动创建新会话
    """

    store = get_store()

    if request.conversation_id:
        conversation = require_conversation(user_id, request.conversation_id)
    else:
        conversation = store.create_conversation(
            user_id=user_id,
            title=build_conversation_title(request.query),
        )

    if conversation["title"] == MysqlStore.DEFAULT_CONVERSATION_TITLE:
        updated = store.update_conversation_title(
            user_id=user_id,
            conversation_id=conversation["id"],
            title=build_conversation_title(request.query),
        )
        if updated:
            conversation = updated

    return conversation


@asynccontextmanager
async def lifespan(_: FastAPI):
    """
    FastAPI 生命周期钩子。

    服务启动时会先执行 yield 前面的内容；
    服务关闭时会执行 yield 后面的内容。
    这里主要负责做启动阶段的一次性初始化。
    """

    get_store()
    print_startup_summary()
    yield


# app 就是整个 FastAPI 应用对象。
app = FastAPI(
    title="Robot Agent API",
    version="2.0.0",
    lifespan=lifespan,
    description="扫地机器人智能客服 API",
)


# CORS 用来解决前后端端口不同导致的跨域问题。
app.add_middleware(
    CORSMiddleware,
    allow_origins=api_conf["cors_allow_origins"],
    allow_methods=api_conf["cors_allow_methods"],
    allow_headers=api_conf["cors_allow_headers"],
    allow_credentials=True,
)


# 这里决定 /web/ 应该从哪个目录读取前端页面。
frontend_root = Path(__file__).resolve().parent / "frontend"
frontend_dist = frontend_root / "dist"
frontend_dir = frontend_dist if frontend_dist.exists() else frontend_root
if frontend_dir.exists():
    app.mount("/web", StaticFiles(directory=frontend_dir, html=True), name="web")


@app.get(f"{api_conf['api_prefix']}/health")
def health_check():
    """健康检查接口，常用于判断服务是否启动成功。"""

    return {"status": "ok"}


@app.post(f"{api_conf['api_prefix']}/auth/register", response_model=AuthResponse)
def register(request: AuthRequest, response: Response):
    """
    注册接口。

    用户注册成功后，会立刻创建登录 session，
    所以前端拿到返回 token 后可以直接进入系统。
    """

    try:
        user = get_store().create_user(request.username, request.password)
        session = get_store().create_session(user["id"])
        set_auth_cookie(response, session["token"])
        return {
            "token": session["token"],
            "expires_at": session["expires_at"],
            "user": user,
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.post(f"{api_conf['api_prefix']}/auth/login", response_model=AuthResponse)
def login(request: AuthRequest, response: Response):
    """
    登录接口。

    核心逻辑：
    1. 校验用户名密码
    2. 创建新的登录 session
    3. 把 token 返回给前端
    """

    user = get_store().authenticate_user(request.username, request.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误。",
        )

    session = get_store().create_session(user["id"])
    set_auth_cookie(response, session["token"])
    return {
        "token": session["token"],
        "expires_at": session["expires_at"],
        "user": user,
    }


@app.post(f"{api_conf['api_prefix']}/auth/logout")
def logout(
    response: Response,
    authorization: str | None = Header(default=None),
    cookie_token: str | None = Cookie(
        default=None,
        alias=str(api_conf.get("auth_cookie_name", "robot_agent_session")),
    ),
):
    """退出登录，本质上就是删除当前 token 对应的 session。"""

    token = extract_token(authorization, cookie_token)
    get_store().delete_session(token)
    clear_auth_cookie(response)
    return {"status": "ok"}


@app.get(f"{api_conf['api_prefix']}/auth/me", response_model=UserResponse)
def me(current_user: dict = Depends(get_current_user)):
    """返回当前登录用户的信息。"""

    return current_user


@app.get(
    f"{api_conf['api_prefix']}/conversations",
    response_model=list[ConversationResponse],
)
def list_conversations(current_user: dict = Depends(get_current_user)):
    """获取左侧“最近会话”列表。"""

    return get_store().list_conversations(current_user["id"])


@app.post(
    f"{api_conf['api_prefix']}/conversations",
    response_model=ConversationResponse,
)
def create_conversation(
    request: ConversationCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    """创建一个新会话。"""

    return get_store().create_conversation(current_user["id"], request.title)


@app.delete(f"{api_conf['api_prefix']}/conversations/{{conversation_id}}")
def delete_conversation(
    conversation_id: int,
    current_user: dict = Depends(get_current_user),
):
    deleted = get_store().delete_conversation(current_user["id"], conversation_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="会话不存在。",
        )

    return {
        "status": "ok",
        "conversation_id": conversation_id,
    }


@app.get(
    f"{api_conf['api_prefix']}/conversations/{{conversation_id}}/messages",
    response_model=list[MessageResponse],
)
def get_conversation_messages(
    conversation_id: int,
    current_user: dict = Depends(get_current_user),
):
    """获取某个会话下的全部历史消息。"""

    try:
        return get_store().list_messages(current_user["id"], conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.post(f"{api_conf['api_prefix']}/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
):
    """
    普通聊天接口：最后一次性返回完整回答。

    处理顺序：
    1. 确保本次请求有一个合法会话
    2. 保存用户当前这条消息
    3. 读取当前会话的历史消息，作为多轮记忆
    4. 调用 Agent 生成回答
    5. 保存助手回答
    6. 把结果返回给前端
    """

    conversation = ensure_conversation(current_user["id"], payload)
    store = get_store()
    user_query = payload.query.strip()

    # 先保存当前用户消息，这样后面读取历史时能把“这次问题”也带进去。
    store.save_message(conversation["id"], "user", user_query, [])

    # 把当前会话的历史消息整理成 Agent 能读懂的格式。
    history_messages = build_history_messages(current_user["id"], conversation["id"])

    try:
        set_request_runtime_context(
            build_request_runtime_context(
                request=http_request,
                current_user=current_user,
                payload=payload,
                conversation_id=conversation["id"],
            )
        )
        try:
            result = get_agent().execute(user_query, history_messages=history_messages)
        finally:
            clear_request_runtime_context()

        # 如果前端不需要思考过程，就只返回最终回答。
        thinking = result["thinking"] if payload.include_thinking else []
        store.save_message(conversation["id"], "assistant", result["answer"], thinking)
        return {
            "conversation_id": conversation["id"],
            "answer": result["answer"],
            "thinking": thinking,
        }
    except Exception as exc:
        error_message = f"请求失败：{exc}"
        store.save_message(conversation["id"], "assistant", error_message, [])
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@app.post(f"{api_conf['api_prefix']}/chat/stream")
def chat_stream(
    payload: ChatRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
):
    """
    流式聊天接口：模型一边生成，后端一边把内容推给前端。

    和普通 chat 的区别是：
    - chat: 生成完成后一次性返回
    - chat_stream: 边生成边返回，更适合聊天打字效果
    """

    conversation = ensure_conversation(current_user["id"], payload)
    store = get_store()
    user_query = payload.query.strip()
    store.save_message(conversation["id"], "user", user_query, [])
    history_messages = build_history_messages(current_user["id"], conversation["id"])
    runtime_context = build_request_runtime_context(
        request=http_request,
        current_user=current_user,
        payload=payload,
        conversation_id=conversation["id"],
    )

    def event_generator():
        """
        生成器函数。

        每次 yield 一段字符串，FastAPI 就会立刻把这一段往前端发，
        所以它非常适合实现流式输出。
        """

        thinking: list[str] = []
        answer_parts: list[str] = []
        set_request_runtime_context(runtime_context)

        try:
            for event in get_agent().execute_stream(
                user_query,
                history_messages=history_messages,
            ):
                if event["type"] == "process":
                    thinking.append(event["content"])
                elif event["type"] == "answer":
                    answer_parts.append(event["content"])

                # include_thinking=True 时，思考过程和回答都实时推送；
                # 否则只推送最终回答片段。
                if event["type"] == "answer" or payload.include_thinking:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

            # 流式结束后，把多个回答片段拼成完整文本，再保存到数据库。
            answer = "".join(answer_parts).strip()
            saved_thinking = thinking if payload.include_thinking else []
            store.save_message(conversation["id"], "assistant", answer, saved_thinking)

            # 给前端一个 done 事件，表示本次生成已经结束。
            done_payload = {
                "type": "done",
                "conversation_id": conversation["id"],
                "answer": answer,
                "thinking": saved_thinking,
            }
            yield f"data: {json.dumps(done_payload, ensure_ascii=False)}\n\n"
        except Exception as exc:
            error_message = f"请求失败：{exc}"
            store.save_message(conversation["id"], "assistant", error_message, [])
            error_payload = {
                "type": "error",
                "message": str(exc),
                "conversation_id": conversation["id"],
            }
            yield f"data: {json.dumps(error_payload, ensure_ascii=False)}\n\n"
        finally:
            clear_request_runtime_context()

    # SSE（Server-Sent Events）标准响应类型。
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    # 直接执行 python api_server.py 时，会从这里启动服务。
    uvicorn.run(
        "api_server:app",
        host=api_conf["host"],
        port=int(api_conf["port"]),
        reload=False,
        log_level=str(api_conf.get("uvicorn_log_level", "warning")),
        access_log=bool(api_conf.get("uvicorn_access_log", False)),
    )
