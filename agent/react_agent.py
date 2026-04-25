import json

from langchain.agents import create_agent

# noinspection PyUnresolvedReferences
from agent.tools.agent_tools import (
    get_current_datetime,
    get_current_month,
    get_user_location,
    get_weather,
    rag_summarize,
)
# noinspection PyUnresolvedReferences
from agent.tools.middleware import (
    log_before_model,
    monitor_tool,
)
from model.factory import chat_model
from utils.config_handler import api_conf
from utils.logger_handler import logger
from utils.prompt_loader import load_system_prompts


class ReactAgent:
    TOOL_LABELS = {
        "rag_summarize": "知识库检索",
        "get_weather": "天气查询",
        "get_user_location": "位置定位",
        "get_current_month": "当前月份查询",
        "get_current_datetime": "当前时间查询",
    }
    SUMMARY_MESSAGE_PREFIX = "以下是当前会话较早阶段的摘要，请在后续回答中作为上下文参考，不要原样复述：\n"

    def __init__(self):
        self.memory_rounds = max(1, min(int(api_conf.get("conversation_memory_rounds", 6)), 12))
        self.summary_batch_rounds = max(
            1,
            min(
                int(api_conf.get("conversation_summary_batch_rounds", 3)),
                self.memory_rounds,
            ),
        )
        self.summary_max_chars = max(
            200,
            min(int(api_conf.get("conversation_summary_max_chars", 600)), 1200),
        )
        self.agent = create_agent(
            model=chat_model,
            system_prompt=load_system_prompts(),
            tools=[
                rag_summarize,
                get_weather,
                get_user_location,
                get_current_month,
                get_current_datetime,
            ],
            middleware=[monitor_tool, log_before_model],
        )

    @staticmethod
    def _normalize_content(content) -> str:
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(item.get("text", ""))
                else:
                    parts.append(str(item))
            return "".join(parts)

        return str(content or "")

    def _tool_label(self, tool_name: str | None) -> str:
        if not tool_name:
            return "工具"
        return self.TOOL_LABELS.get(tool_name, tool_name)

    @staticmethod
    def _format_args(args) -> str:
        if not args:
            return ""

        normalized_args = args
        if isinstance(args, str):
            stripped_args = args.strip()
            if not stripped_args:
                return ""

            try:
                normalized_args = json.loads(stripped_args)
            except json.JSONDecodeError:
                return ""

        if isinstance(normalized_args, dict):
            formatted_items = []
            for key, value in normalized_args.items():
                if value in (None, "", [], {}):
                    continue

                if isinstance(value, (dict, list)):
                    value_text = json.dumps(value, ensure_ascii=False)
                else:
                    value_text = str(value)
                formatted_items.append(f"{key}={value_text}")

            if not formatted_items:
                return ""

            return "，参数：" + "，".join(formatted_items)

        if isinstance(normalized_args, list):
            if not normalized_args:
                return ""
            return f"，参数：{json.dumps(normalized_args, ensure_ascii=False)}"

        return f"，参数：{normalized_args}"

    @staticmethod
    def _truncate_text(text: str, limit: int = 72) -> str:
        normalized = " ".join(text.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit].rstrip()}..."

    def _format_tool_call(self, tool_name: str | None, args) -> str:
        return f"正在调用{self._tool_label(tool_name)}{self._format_args(args)}。"

    def _format_tool_result(self, tool_name: str | None, content) -> str:
        normalized = self._normalize_content(content).strip()
        if not normalized:
            return f"{self._tool_label(tool_name)}已返回结果。"
        return f"{self._tool_label(tool_name)}已返回：{self._truncate_text(normalized)}"

    @staticmethod
    def _truncate_summary(text: str, limit: int) -> str:
        normalized = "\n".join(line.strip() for line in text.replace("\r", "").splitlines() if line.strip())
        if len(normalized) <= limit:
            return normalized
        return normalized[: limit - 3].rstrip() + "..."

    @staticmethod
    def _normalize_history_messages(
        history_messages: list[dict[str, str]] | None,
    ) -> list[dict[str, str]]:
        normalized_messages: list[dict[str, str]] = []

        for message in history_messages or []:
            role = str(message.get("role", "")).strip()
            if role not in {"system", "user", "assistant"}:
                continue

            content = str(message.get("content", "")).strip()
            if not content:
                continue

            normalized_messages.append(
                {
                    "role": role,
                    "content": content,
                }
            )

        return normalized_messages

    @staticmethod
    def _ensure_latest_query(
        query: str,
        normalized_messages: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        normalized_query = str(query or "").strip()
        if not normalized_query:
            return normalized_messages

        if normalized_messages:
            latest_message = normalized_messages[-1]
            if latest_message["role"] == "user" and latest_message["content"] == normalized_query:
                return normalized_messages

        return [
            *normalized_messages,
            {
                "role": "user",
                "content": normalized_query,
            },
        ]

    def _split_memory_messages(
        self,
        normalized_messages: list[dict[str, str]],
    ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        if not normalized_messages:
            return [], []

        selected_tail: list[dict[str, str]] = []
        user_turns = 0

        for message in reversed(normalized_messages):
            selected_tail.append(message)
            if message["role"] == "user":
                user_turns += 1
                if user_turns >= self.memory_rounds:
                    break

        selected_tail.reverse()
        if len(selected_tail) >= len(normalized_messages):
            return [], normalized_messages

        older_messages = normalized_messages[: len(normalized_messages) - len(selected_tail)]
        return older_messages, selected_tail

    @staticmethod
    def _count_user_turns(messages: list[dict[str, str]]) -> int:
        return sum(1 for message in messages if message.get("role") == "user")

    def _split_summary_batch_messages(
        self,
        older_messages: list[dict[str, str]],
    ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        if not older_messages:
            return [], []

        older_user_turns = self._count_user_turns(older_messages)
        summary_turns = (older_user_turns // self.summary_batch_rounds) * self.summary_batch_rounds
        if summary_turns <= 0:
            return [], older_messages

        summary_messages: list[dict[str, str]] = []
        pending_messages: list[dict[str, str]] = []
        summarized_user_turns = 0
        move_to_pending = False

        for message in older_messages:
            if message["role"] == "user" and summarized_user_turns >= summary_turns:
                move_to_pending = True

            if move_to_pending:
                pending_messages.append(message)
                continue

            summary_messages.append(message)
            if message["role"] == "user":
                summarized_user_turns += 1

        return summary_messages, pending_messages

    def _serialize_messages_for_summary(self, messages: list[dict[str, str]]) -> str:
        role_labels = {
            "system": "系统",
            "user": "用户",
            "assistant": "助手",
        }
        serialized_lines = []

        for index, message in enumerate(messages, start=1):
            role_label = role_labels.get(message["role"], message["role"])
            content = self._truncate_text(message["content"], limit=220)
            serialized_lines.append(f"{index}. {role_label}：{content}")

        return "\n".join(serialized_lines)

    def _fallback_summary(self, messages: list[dict[str, str]]) -> str:
        fallback_lines = []
        for message in messages[-6:]:
            role_label = "用户" if message["role"] == "user" else "助手"
            content = self._truncate_text(message["content"], limit=120)
            fallback_lines.append(f"- {role_label}：{content}")

        return self._truncate_summary("\n".join(fallback_lines), self.summary_max_chars)

    def build_summary_message(self, summary: str) -> dict[str, str] | None:
        normalized_summary = self._truncate_summary(summary.strip(), self.summary_max_chars)
        if not normalized_summary:
            return None

        return {
            "role": "system",
            "content": f"{self.SUMMARY_MESSAGE_PREFIX}{normalized_summary}",
        }

    def _is_summary_message(self, message: dict[str, str]) -> bool:
        return (
            message.get("role") == "system"
            and str(message.get("content", "")).startswith(self.SUMMARY_MESSAGE_PREFIX)
        )

    def split_history_messages(
        self,
        history_messages: list[dict[str, str]] | None,
    ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        filtered_messages: list[dict[str, str]] = []

        for message in history_messages or []:
            role = str(message.get("role", "")).strip()
            if role not in {"system", "user", "assistant"}:
                continue

            content = str(message.get("content", "")).strip()
            if not content:
                continue

            filtered_messages.append(
                {
                    **message,
                    "role": role,
                    "content": content,
                }
            )

        older_messages, recent_messages = self._split_memory_messages(filtered_messages)
        summary_messages, pending_messages = self._split_summary_batch_messages(older_messages)
        return summary_messages, [*pending_messages, *recent_messages]

    def summarize_history(
        self,
        previous_summary: str,
        messages: list[dict[str, str]],
    ) -> str:
        if not messages:
            return self._truncate_summary(previous_summary.strip(), self.summary_max_chars)

        previous_summary_text = previous_summary.strip()
        if previous_summary_text:
            prompt = (
                "请把已有会话摘要和新增的较早对话合并成一份最新摘要，供后续多轮对话记忆使用。\n"
                "请优先保留：用户城市、地面类型、设备型号、故障现象、已尝试步骤、清洁偏好、未解决问题。\n"
                "要求：\n"
                "1. 只保留事实，不要杜撰。\n"
                "2. 输出 4 到 8 条短句，尽量简洁。\n"
                f"3. 总长度控制在 {self.summary_max_chars} 字以内。\n"
                "4. 不要写“用户说”“助手说”等描述。\n"
                "已有摘要：\n"
                f"{previous_summary_text}\n"
                "新增对话内容：\n"
                f"{self._serialize_messages_for_summary(messages)}"
            )
        else:
            prompt = (
                "请将以下较早的客服对话压缩成简洁中文摘要，供后续多轮对话记忆使用。\n"
                "请优先保留：用户城市、地面类型、设备型号、故障现象、已尝试步骤、清洁偏好、未解决问题。\n"
                "要求：\n"
                "1. 只保留事实，不要杜撰。\n"
                "2. 输出 4 到 8 条短句，尽量简洁。\n"
                f"3. 总长度控制在 {self.summary_max_chars} 字以内。\n"
                "4. 不要写“用户说”“助手说”等描述。\n"
                "对话内容：\n"
                f"{self._serialize_messages_for_summary(messages)}"
            )

        try:
            response = chat_model.invoke(prompt)
            summary = self._normalize_content(getattr(response, "content", response)).strip()
            return self._truncate_summary(summary, self.summary_max_chars)
        except Exception as exc:
            logger.warning("[conversation summary]生成历史摘要失败，改用降级摘要。原因：%s", exc)
            fallback_source = messages
            if previous_summary_text:
                fallback_source = [
                    {"role": "system", "content": previous_summary_text},
                    *messages,
                ]
            return self._fallback_summary(fallback_source)

    def _summarize_older_messages(self, messages: list[dict[str, str]]) -> str:
        return self.summarize_history("", messages)

    def _build_input_messages(
        self,
        query: str,
        history_messages: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        normalized_messages = self._normalize_history_messages(history_messages)
        normalized_messages = self._ensure_latest_query(query, normalized_messages)

        if not normalized_messages:
            return [{"role": "user", "content": query}]

        if any(self._is_summary_message(message) for message in normalized_messages):
            return normalized_messages

        older_messages, recent_messages = self._split_memory_messages(normalized_messages)
        summary_messages, pending_messages = self._split_summary_batch_messages(older_messages)
        prepared_messages: list[dict[str, str]] = []

        if summary_messages:
            summary = self._summarize_older_messages(summary_messages)
            summary_message = self.build_summary_message(summary)
            if summary_message:
                prepared_messages.append(summary_message)

        prepared_messages.extend(pending_messages)
        prepared_messages.extend(recent_messages)
        return prepared_messages

    def execute_stream(
        self,
        query: str,
        history_messages: list[dict[str, str]] | None = None,
    ):
        input_dict = {
            "messages": self._build_input_messages(query, history_messages),
        }

        emitted_tool_calls = set()
        emitted_tool_results = set()
        streamed_answer_ids = set()
        emitted_answer_signatures = set()

        for mode, payload in self.agent.stream(
            input_dict,
            stream_mode=["messages", "values"],
        ):
            if mode == "messages":
                message, metadata = payload
                tool_call_chunks = getattr(message, "tool_call_chunks", None) or []

                for tool_call_chunk in tool_call_chunks:
                    tool_name = tool_call_chunk.get("name")
                    if not tool_name:
                        continue

                    signature = tool_call_chunk.get("id") or (
                        tool_name,
                        tool_call_chunk.get("index", 0),
                    )
                    if signature in emitted_tool_calls:
                        continue

                    emitted_tool_calls.add(signature)
                    yield {
                        "type": "process",
                        "content": self._format_tool_call(tool_name, tool_call_chunk.get("args")),
                    }

                if getattr(message, "type", "") == "tool":
                    signature = getattr(message, "tool_call_id", None) or (
                        getattr(message, "name", None),
                        self._normalize_content(getattr(message, "content", "")),
                    )
                    if signature not in emitted_tool_results:
                        emitted_tool_results.add(signature)
                        yield {
                            "type": "process",
                            "content": self._format_tool_result(
                                getattr(message, "name", None),
                                getattr(message, "content", ""),
                            ),
                        }

                content = self._normalize_content(getattr(message, "content", ""))
                if content and metadata.get("langgraph_node") == "model":
                    message_id = getattr(message, "id", None)
                    if message_id:
                        streamed_answer_ids.add(message_id)

                    yield {
                        "type": "answer",
                        "content": content,
                    }

                continue

            latest_message = payload["messages"][-1]
            message_type = getattr(latest_message, "type", "")
            if message_type != "ai":
                continue

            tool_calls = getattr(latest_message, "tool_calls", None) or []
            if tool_calls:
                for tool_call in tool_calls:
                    signature = tool_call.get("id") or (
                        tool_call.get("name"),
                        str(tool_call.get("args", "")),
                    )
                    if signature in emitted_tool_calls:
                        continue

                    emitted_tool_calls.add(signature)
                    yield {
                        "type": "process",
                        "content": self._format_tool_call(
                            tool_call.get("name"),
                            tool_call.get("args"),
                        ),
                    }
                continue

            content = self._normalize_content(getattr(latest_message, "content", "")).strip()
            if not content:
                continue

            message_id = getattr(latest_message, "id", None)
            signature = (message_id, content)
            if message_id in streamed_answer_ids or signature in emitted_answer_signatures:
                continue

            emitted_answer_signatures.add(signature)
            yield {
                "type": "answer",
                "content": content,
            }

    def execute(
        self,
        query: str,
        history_messages: list[dict[str, str]] | None = None,
    ) -> dict[str, list[str] | str]:
        thinking: list[str] = []
        answer_parts: list[str] = []

        for event in self.execute_stream(query, history_messages=history_messages):
            if event["type"] == "process":
                thinking.append(event["content"])
            else:
                answer_parts.append(event["content"])

        return {
            "thinking": thinking,
            "answer": "".join(answer_parts).strip(),
        }


if __name__ == "__main__":
    agent = ReactAgent()
    for event in agent.execute_stream("石家庄现在的天气适合湿拖吗？"):
        print(f"[{event['type']}] {event['content']}", flush=True)
