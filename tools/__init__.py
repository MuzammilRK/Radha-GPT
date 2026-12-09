from tools import builtin  # noqa: F401  (registers the built-in tools)
from tools import system  # noqa: F401  (web + device tools)
from tools.registry import (  # noqa: F401
    ApprovalRequired,
    ToolDef,
    ToolPermissionError,
    all_tools,
    call,
    get_tool,
)

system.register_system_tools()
