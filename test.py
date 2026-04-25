from pydantic import BaseModel, Field

class MessageResponse(BaseModel):
    """聊天窗口中一条消息的结构。"""
    id: int
    role: str
    content: str
    # noinspection PyDataclass
    thinking: list[str] = Field(default_factory=list)
    created_at: str

# 测试实例化
msg = MessageResponse(
    id=1,
    role="user",
    content="你好",
    created_at="2025-04-14 12:00:00"
)
print(msg)
# 输出：id=1 role='user' content='你好' thinking=[] created_at='2025-04-14 12:00:00'

