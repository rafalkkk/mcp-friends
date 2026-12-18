from .server import mcp


def main() -> None:
    mcp.run(transport="streamable-http", port=10102, host="0.0.0.0")
