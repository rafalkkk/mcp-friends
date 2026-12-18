import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()  # must run before importing modules that read the environment

from fastmcp import FastMCP
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.dependencies import get_access_token

from database import mcp as db_mcp
from random_quotes import mcp as quotes_mcp
from permissions import USERS_FILE, _permissions_of

auth_provider = GitHubProvider(
    client_id=os.environ["GITHUB_CLIENT_ID"],
    client_secret=os.environ["GITHUB_CLIENT_SECRET"],
    base_url=os.environ["PUBLIC_BASE_URL"],
    redirect_path=urlsplit(os.environ["GITHUB_REDIRECT_URI"]).path,
    jwt_signing_key=os.environ["JWT_SECRET"],
)

mcp = FastMCP(name="Secure MCP", auth=auth_provider)

# Each sub-server protects its own tools with @mcp.tool(auth=requires(...)).
mcp.mount(db_mcp)
mcp.mount(quotes_mcp)


@mcp.tool
def whoami() -> dict:
    """Show who is logged in and which permissions they have (from users.json)."""
    token = get_access_token()
    if token is None:
        raise PermissionError("Authentication required")

    return {
        "client_id": token.client_id,
        "claims": token.claims,
        "permissions": sorted(_permissions_of(int(token.claims["sub"]))),
    }


if __name__ == "__main__":
    print(f"Users file: {USERS_FILE}")
    mcp.run(transport="http", host="127.0.0.1", port=8000)
