from typing import Callable

from langchain.agents import AgentState
from langchain.agents.middleware import before_model, wrap_tool_call
from langchain.tools.tool_node import ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from utils.logger_handler import logger


@wrap_tool_call
def monitor_tool(
    request: ToolCallRequest,
    handler: Callable[[ToolCallRequest], ToolMessage | Command],
) -> ToolMessage | Command:
    logger.info("[tool monitor]执行工具：%s", request.tool_call["name"])
    logger.info("[tool monitor]传入参数：%s", request.tool_call["args"])

    try:
        result = handler(request)
        logger.info("[tool monitor]工具%s调用成功", request.tool_call["name"])
        return result
    except Exception as exc:
        logger.error("工具%s调用失败，原因：%s", request.tool_call["name"], exc)
        raise


@before_model
def log_before_model(state: AgentState, runtime: Runtime):
    logger.info("[log_before_model]即将调用模型，带有%s条消息。", len(state["messages"]))
    logger.debug(
        "[log_before_model]%s | %s",
        type(state["messages"][-1]).__name__,
        state["messages"][-1].content.strip(),
    )
    return None
