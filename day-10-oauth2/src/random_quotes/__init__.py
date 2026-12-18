from .server import mcp
from .resources import QUOTES



def main() -> None:
    mcp.run(transport="streamable-http", port=10101, host="0.0.0.0")
