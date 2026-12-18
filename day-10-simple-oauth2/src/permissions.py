import json
import os
from pathlib import Path

from fastmcp.server.auth import AuthCheck, AuthContext

USERS_FILE = Path(__file__).resolve().parents[1] / os.environ.get(
    "USERS_CONFIG_FILE", "users.json"
)


def _permissions_of(github_id: int) -> set[str]:
    users = json.loads(USERS_FILE.read_text(encoding="utf-8"))["users"]
    return {
        perm for user in users if user["github_id"] == github_id
        for perm in user["permissions"]
    }


def requires(permission: str) -> AuthCheck:
    """Auth check: the GitHub user must have `permission` listed in users.json."""

    def check(ctx: AuthContext) -> bool:
        if ctx.token is None:
            return False
        github_id = int(ctx.token.claims["sub"])  # standard token's field sub == subject 
        return permission in _permissions_of(github_id)

    return check
