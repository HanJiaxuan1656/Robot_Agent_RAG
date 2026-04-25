import hashlib
import hmac
import json
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymysql
from pymysql.cursors import DictCursor

from utils.config_handler import api_conf
from utils.logger_handler import logger


class MysqlStore:
    DEFAULT_CONVERSATION_TITLE = "新对话"

    def __init__(self):
        mysql_conf = api_conf.get("mysql", {})
        self.host = str(mysql_conf.get("host", "127.0.0.1"))
        self.port = int(mysql_conf.get("port", 3306))
        self.user = str(mysql_conf.get("user", "robot_agent"))
        self.password = str(mysql_conf.get("password", "change_me"))
        self.database = str(mysql_conf.get("database", "robot_agent"))
        self.charset = str(mysql_conf.get("charset", "utf8mb4"))
        self.connect_timeout = int(mysql_conf.get("connect_timeout", 5))
        self.session_expire_days = int(mysql_conf.get("session_expire_days", 7))
        self.display_timezone = ZoneInfo(str(api_conf.get("display_timezone", "Asia/Shanghai")))
        self.allow_local_root_fallback = (
            self.host in {"127.0.0.1", "localhost"}
            and not os.getenv("MYSQL_USER")
            and not os.getenv("MYSQL_PASSWORD")
        )

        # 数据库和表结构改为手动初始化，不在运行时自动建库建表。
    #时区转换
    def _serialize_datetime(self, value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(self.display_timezone).isoformat(timespec="seconds")

    @contextmanager
    def connection(self, *, use_database: bool = True):
        params = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "charset": self.charset,
            "autocommit": True,
            "connect_timeout": self.connect_timeout,
            "cursorclass": DictCursor, #查询结果以字典形式返回
        }

        if use_database:
            params["database"] = self.database

        try:
            conn = pymysql.connect(**params)
        except pymysql.MySQLError:
            if not self.allow_local_root_fallback or (self.user, self.password) == ("root", "root"):
                raise

            logger.warning("[mysql] 使用配置中的账号连接失败，已回退到本地开发凭据 root/root。")
            self.user = "root"
            self.password = "root"
            params["user"] = self.user
            params["password"] = self.password
            conn = pymysql.connect(**params)

        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _conversation_select_sql() -> str:
        return """
            SELECT
                c.id,
                c.title,
                c.summary_text,
                c.summary_message_id,
                c.created_at,
                c.updated_at,
                (
                    SELECT m.content
                    FROM messages m
                    WHERE m.conversation_id = c.id
                      AND m.role = 'user'
                    ORDER BY m.id ASC
                    LIMIT 1
                ) AS first_question,
                (
                    SELECT m.content
                    FROM messages m
                    WHERE m.conversation_id = c.id
                      AND m.role = 'user'
                    ORDER BY m.id DESC
                    LIMIT 1
                ) AS preview
            FROM conversations c
        """

    @staticmethod
    def _normalize_username(username: str) -> str:
        return username.strip()

    @staticmethod
    def _validate_credentials(username: str, password: str):
        if len(username) < 3:
            raise ValueError("用户名至少需要 3 个字符。")
        if len(username) > 64:
            raise ValueError("用户名不能超过 64 个字符。")
        if len(password) < 6:
            raise ValueError("密码至少需要 6 个字符。")

    @staticmethod
    def _hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
        salt_bytes = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
        hashed = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt_bytes,
            120000,
        )
        return hashed.hex(), salt_bytes.hex()

    @staticmethod
    def _serialize_thinking(thinking: list[str] | None) -> str | None:
        if not thinking:
            return None
        return json.dumps(thinking, ensure_ascii=False)

    @staticmethod
    def _deserialize_thinking(raw: str | None) -> list[str]:
        if not raw:
            return []
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            return []
        return value if isinstance(value, list) else []

    def create_user(self, username: str, password: str) -> dict:
        normalized_username = self._normalize_username(username)
        self._validate_credentials(normalized_username, password)
        password_hash, password_salt = self._hash_password(password)

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE username = %s", (normalized_username,))
                if cursor.fetchone():
                    raise ValueError("用户名已存在。")

                cursor.execute(
                    """
                    INSERT INTO users (username, password_hash, password_salt)
                    VALUES (%s, %s, %s)
                    """,
                    (normalized_username, password_hash, password_salt),
                )
                user_id = cursor.lastrowid

        return {"id": user_id, "username": normalized_username}

    def authenticate_user(self, username: str, password: str) -> dict | None:
        normalized_username = self._normalize_username(username)

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, username, password_hash, password_salt
                    FROM users
                    WHERE username = %s
                    """,
                    (normalized_username,),
                )
                user = cursor.fetchone()

        if not user:
            return None

        password_hash, _ = self._hash_password(password, user["password_salt"])
        if not hmac.compare_digest(password_hash, user["password_hash"]):
            return None

        return {
            "id": user["id"],
            "username": user["username"],
        }

    def create_session(self, user_id: int) -> dict:
        token = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(days=self.session_expire_days)

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO auth_sessions (token, user_id, expires_at)
                    VALUES (%s, %s, %s)
                    """,
                    (token, user_id, expires_at),
                )

        return {
            "token": token,
            "expires_at": self._serialize_datetime(expires_at),
        }

    def delete_session(self, token: str):
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM auth_sessions WHERE token = %s", (token,))

    def get_user_by_token(self, token: str) -> dict | None:
        now = datetime.utcnow()

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM auth_sessions WHERE expires_at < %s", (now,))
                cursor.execute(
                    """
                    SELECT u.id, u.username
                    FROM auth_sessions s
                    JOIN users u ON u.id = s.user_id
                    WHERE s.token = %s AND s.expires_at >= %s
                    """,
                    (token, now),
                )
                user = cursor.fetchone()

        return user

    def list_conversations(self, user_id: int) -> list[dict]:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    f"""
                    {self._conversation_select_sql()}
                    WHERE c.user_id = %s
                    ORDER BY c.updated_at DESC, c.id DESC
                    """,
                    (user_id,),
                )
                rows = cursor.fetchall()

        return [self._format_conversation(row) for row in rows]

    def create_conversation(self, user_id: int, title: str | None = None) -> dict:
        final_title = (title or "").strip() or self.DEFAULT_CONVERSATION_TITLE

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO conversations (user_id, title)
                    VALUES (%s, %s)
                    """,
                    (user_id, final_title),
                )
                conversation_id = cursor.lastrowid

        conversation = self.get_conversation(user_id, conversation_id)
        if conversation is None:
            raise ValueError("创建会话失败。")
        return conversation

    def get_conversation(self, user_id: int, conversation_id: int) -> dict | None:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    f"""
                    {self._conversation_select_sql()}
                    WHERE c.user_id = %s AND c.id = %s
                    """,
                    (user_id, conversation_id),
                )
                row = cursor.fetchone()

        return self._format_conversation(row) if row else None

    def update_conversation_title(self, user_id: int, conversation_id: int, title: str) -> dict | None:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE conversations
                    SET title = %s, updated_at = %s
                    WHERE id = %s AND user_id = %s
                    """,
                    (title, datetime.utcnow(), conversation_id, user_id),
                )

        return self.get_conversation(user_id, conversation_id)

    def update_conversation_summary(
        self,
        user_id: int,
        conversation_id: int,
        summary_text: str,
        summary_message_id: int | None,
    ) -> dict | None:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE conversations
                    SET summary_text = %s, summary_message_id = %s
                    WHERE id = %s AND user_id = %s
                    """,
                    (
                        summary_text,
                        summary_message_id,
                        conversation_id,
                        user_id,
                    ),
                )

        return self.get_conversation(user_id, conversation_id)

    def delete_conversation(self, user_id: int, conversation_id: int) -> bool:
        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM conversations
                    WHERE id = %s AND user_id = %s
                    """,
                    (conversation_id, user_id),
                )
                deleted_rows = cursor.rowcount

        return deleted_rows > 0

    def save_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        thinking: list[str] | None = None,
    ) -> dict:
        payload = self._serialize_thinking(thinking)
        now = datetime.utcnow()

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO messages (conversation_id, role, content, thinking_json, created_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (conversation_id, role, content, payload, now),
                )
                message_id = cursor.lastrowid

                cursor.execute(
                    """
                    UPDATE conversations
                    SET updated_at = %s
                    WHERE id = %s
                    """,
                    (now, conversation_id),
                )

        return {
            "id": message_id,
            "role": role,
            "content": content,
            "thinking": thinking or [],
            "created_at": self._serialize_datetime(now),
        }

    def list_messages(self, user_id: int, conversation_id: int) -> list[dict]:
        conversation = self.get_conversation(user_id, conversation_id)
        if not conversation:
            raise ValueError("会话不存在。")

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, role, content, thinking_json, created_at
                    FROM messages
                    WHERE conversation_id = %s
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                )
                rows = cursor.fetchall()

        return [
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "thinking": self._deserialize_thinking(row.get("thinking_json")),
                "created_at": self._serialize_datetime(row["created_at"]),
            }
            for row in rows
        ]

    def list_messages_after_id(
        self,
        user_id: int,
        conversation_id: int,
        after_message_id: int | None = None,
    ) -> list[dict]:
        conversation = self.get_conversation(user_id, conversation_id)
        if not conversation:
            raise ValueError("会话不存在。")

        normalized_after_id = int(after_message_id or 0)

        with self.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, role, content, thinking_json, created_at
                    FROM messages
                    WHERE conversation_id = %s AND id > %s
                    ORDER BY id ASC
                    """,
                    (conversation_id, normalized_after_id),
                )
                rows = cursor.fetchall()

        return [
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "thinking": self._deserialize_thinking(row.get("thinking_json")),
                "created_at": self._serialize_datetime(row["created_at"]),
            }
            for row in rows
        ]

    def _format_conversation(self, row: dict) -> dict:
        preview = (row.get("preview") or "").replace("\n", " ").strip()
        first_question = (row.get("first_question") or "").replace("\n", " ").strip()
        title = first_question or (row.get("title") or "").replace("\n", " ").strip()
        if not title:
            title = preview or self.DEFAULT_CONVERSATION_TITLE
        return {
            "id": row["id"],
            "title": title[:80],
            "preview": preview[:80],
            "created_at": self._serialize_datetime(row["created_at"]),
            "updated_at": self._serialize_datetime(row["updated_at"]),
            "summary_text": (row.get("summary_text") or "").strip(),
            "summary_message_id": row.get("summary_message_id"),
        }
