import time
from html import escape

import streamlit as st

from agent.react_agent import ReactAgent


STREAM_DELAY_SECONDS = 0.01
WELCOME_MESSAGE = """我是扫地机器人和扫拖一体机器人的专业智能客服，可以为你提供这些帮助：
- 解答扫地/扫拖机器人的使用方法、故障排查、维护保养等问题；
- 根据家庭环境（地面类型、湿度、天气）给出个性化清洁建议；
- 推荐更适合你需求的功能设置和清洁策略。
如果你有相关问题，随时告诉我。"""

st.title("智能扫拖机器人客服")
st.divider()

st.markdown(
    """
    <style>
    .user-row {
        display: flex;
        justify-content: flex-end;
        margin: 0 0 1rem;
    }
    .user-bubble {
        max-width: min(78%, 720px);
        background: linear-gradient(135deg, #dcf8c6 0%, #c9f1b2 100%);
        border: 1px solid #bfe7aa;
        color: #1f2937;
        border-radius: 18px 18px 4px 18px;
        padding: 11px 15px;
        font-size: 15px;
        line-height: 1.6;
        box-shadow: 0 6px 16px rgba(157, 199, 129, 0.18);
        white-space: pre-wrap;
        word-break: break-word;
        position: relative;
    }
    .user-bubble::after {
        content: "";
        position: absolute;
        right: -7px;
        bottom: 0;
        width: 14px;
        height: 14px;
        background: #c9f1b2;
        border-right: 1px solid #bfe7aa;
        border-bottom: 1px solid #bfe7aa;
        border-bottom-right-radius: 4px;
        transform: rotate(-35deg) translate(1px, 6px);
    }
    .thought-card {
        background: #f6f7fb;
        border: 1px solid #e6e8ef;
        border-radius: 14px;
        margin-bottom: 10px;
        overflow: hidden;
    }
    .thought-card summary {
        list-style: none;
        cursor: pointer;
        padding: 12px 14px;
        font-size: 13px;
        font-weight: 600;
        color: #5b6475;
        user-select: none;
        display: flex;
        align-items: center;
        gap: 8px;
    }
    .thought-card summary::-webkit-details-marker {
        display: none;
    }
    .thought-card[open] summary {
        border-bottom: 1px solid #e6e8ef;
        background: #f1f3f8;
    }
    .thought-arrow {
        width: 9px;
        height: 9px;
        border-right: 2px solid #7b8698;
        border-bottom: 2px solid #7b8698;
        transform: rotate(-45deg);
        transition: transform 0.18s ease;
        flex: 0 0 auto;
        margin-top: -1px;
    }
    .thought-card[open] .thought-arrow {
        transform: rotate(45deg);
    }
    .thought-label {
        flex: 1 1 auto;
    }
    .thought-body {
        padding: 10px 14px 12px;
    }
    .thought-step {
        font-size: 13px;
        line-height: 1.65;
        color: #4b5565;
        margin: 4px 0;
        white-space: pre-wrap;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def render_user_message(content: str):
    escaped_content = escape(content).replace("\n", "<br>")
    st.markdown(
        (
            "<div class='user-row'>"
            f"<div class='user-bubble'>{escaped_content}</div>"
            "</div>"
        ),
        unsafe_allow_html=True,
    )


def render_thinking_card(steps: list[str], placeholder=None, initially_open=False):
    if not steps:
        if placeholder is not None:
            placeholder.empty()
        return

    step_html = "".join(
        f"<div class='thought-step'>{index}. {escape(step)}</div>"
        for index, step in enumerate(steps, start=1)
    )
    open_attr = " open" if initially_open else ""
    card_html = (
        f"<details class='thought-card'{open_attr}>"
        "<summary>"
        "<span class='thought-arrow'></span>"
        "<span class='thought-label'>鎬濊€冭繃绋?/span>"
        "</summary>"
        f"<div class='thought-body'>{step_html}</div>"
        "</details>"
    )

    if placeholder is None:
        st.markdown(card_html, unsafe_allow_html=True)
    else:
        placeholder.markdown(card_html, unsafe_allow_html=True)


def stream_text(text: str):
    for char in text:
        time.sleep(STREAM_DELAY_SECONDS)
        yield char


def stream_thinking_step(
    placeholder,
    stored_steps: list[str],
    incoming_step: str,
):
    partial_step = ""
    for char in stream_text(incoming_step):
        partial_step += char
        render_thinking_card(
            [*stored_steps, partial_step],
            placeholder,
            initially_open=True,
        )

    stored_steps.append(incoming_step)


def stream_answer_chunk(
    placeholder,
    current_text: str,
    incoming_chunk: str,
) -> str:
    partial_text = ""
    for char in stream_text(incoming_chunk):
        partial_text += char
        placeholder.markdown(current_text + partial_text)

    return current_text + incoming_chunk


def build_recent_history(messages: list[dict]) -> list[dict[str, str]]:
    selected_messages: list[dict[str, str]] = []

    for message in messages:
        role = str(message.get("role", "")).strip()
        if role not in {"user", "assistant"}:
            continue

        content = str(message.get("content", "")).strip()
        if not content:
            continue

        selected_messages.append(
            {
                "role": role,
                "content": content,
            }
        )
    return selected_messages


if "agent" not in st.session_state:
    st.session_state["agent"] = ReactAgent()

if "messages" not in st.session_state:
    st.session_state["messages"] = [
        {
            "role": "assistant",
            "content": WELCOME_MESSAGE,
            "thinking": [],
        }
    ]

for message in st.session_state["messages"]:
    if message["role"] == "user":
        render_user_message(message["content"])
    else:
        with st.chat_message(message["role"]):
            thinking_steps = message.get("thinking") or message.get("process")
            if message["role"] == "assistant" and thinking_steps:
                render_thinking_card(thinking_steps)
            st.markdown(message["content"])

prompt = st.chat_input("请输入你的问题")

if prompt:
    render_user_message(prompt)
    st.session_state["messages"].append({"role": "user", "content": prompt})

    thinking_steps: list[str] = []
    final_response = ""
    thinking_placeholder = st.empty()
    answer_placeholder = None

    with st.spinner("鏅鸿兘瀹㈡湇鎬濊€冧腑..."):
        try:
            history_messages = build_recent_history(st.session_state["messages"])
            for event in st.session_state["agent"].execute_stream(
                prompt,
                history_messages=history_messages,
            ):
                if event["type"] == "process":
                    stream_thinking_step(
                        thinking_placeholder,
                        thinking_steps,
                        event["content"],
                    )
                else:
                    if answer_placeholder is None:
                        answer_placeholder = st.chat_message("assistant").empty()
                    final_response = stream_answer_chunk(
                        answer_placeholder,
                        final_response,
                        event["content"],
                    )

            if not final_response:
                final_response = "这次没有生成最终回答，请稍后再试。"
                if answer_placeholder is None:
                    answer_placeholder = st.chat_message("assistant").empty()
                answer_placeholder.write(final_response)
        except Exception as exc:
            final_response = f"绯荤粺鏆傛椂涓嶅彲鐢紝璇风◢鍚庡啀璇曘€傞敊璇俊鎭細{exc}"
            st.chat_message("assistant").write(final_response)

    thinking_placeholder.empty()

    st.session_state["messages"].append(
        {
            "role": "assistant",
            "content": final_response,
            "thinking": thinking_steps,
        }
    )
    st.rerun()

