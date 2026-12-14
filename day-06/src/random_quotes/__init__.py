from .resources import QUOTES
from .server import mcp

def main() -> None:
    mcp.run(transport="streamable-http")
