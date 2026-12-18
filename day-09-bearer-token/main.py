# main.py
import json
import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fastapi import FastAPI
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from database import mcp as db_mcp
from random_quotes import mcp as quotes_mcp

# Permissions definitions (could be defined in external config)
RANDOM_QUOTES_PERM = "RANDOM_QUOTES_PERM"
DATABASE_PERM = "DATABASE_PERM"
MCP_PATH_PERMISSIONS = {
    "/random_quotes": RANDOM_QUOTES_PERM,
    "/database": DATABASE_PERM,
}
ALLOWED_PERMISSIONS = frozenset(MCP_PATH_PERMISSIONS.values())

# Data structure for bearer token record (could be saved in database)
@dataclass(frozen=True)
class BearerToken:
    value: str
    valid_from: date
    valid_until: date
    permissions: frozenset[str]


# loading bearer tokens from a JSON file
def load_bearer_tokens(path: Path) -> tuple[BearerToken, ...]:
    try:
        token_data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise RuntimeError(f"Bearer-token file not found: {path}") from error
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Invalid JSON in bearer-token file: {path}") from error

    if not isinstance(token_data, dict) or not isinstance(
        token_data.get("tokens"), list
    ):
        raise RuntimeError("Bearer-token file must contain a 'tokens' array.")

    tokens: list[BearerToken] = []
    seen_values: set[str] = set()
    for index, entry in enumerate(token_data["tokens"]):
        if not isinstance(entry, dict):
            raise RuntimeError(f"Bearer-token entry at index {index} must be an object.")

        value = entry.get("token")
        valid_from_value = entry.get("valid_from")
        valid_until_value = entry.get("valid_until")
        permission_values = entry.get("permissions")

        if not isinstance(value, str) or len(value) != 8 or not value.isalnum():
            raise RuntimeError(
                f"Bearer-token entry at index {index} must be an 8-character "
                "alphanumeric string."
            )
        if value in seen_values:
            raise RuntimeError(f"Duplicate bearer token at index {index}.")
        seen_values.add(value)

        if not isinstance(valid_from_value, str) or not isinstance(
            valid_until_value, str
        ):
            raise RuntimeError(
                f"Bearer-token entry at index {index} must have valid_from and "
                "valid_until dates in YYYY-MM-DD format."
            )
        try:
            valid_from = date.fromisoformat(valid_from_value)
            valid_until = date.fromisoformat(valid_until_value)
        except ValueError as error:
            raise RuntimeError(
                f"Bearer-token entry at index {index} has an invalid validity date."
            ) from error
        if valid_from > valid_until:
            raise RuntimeError(
                f"Bearer-token entry at index {index} has valid_from after valid_until."
            )

        if (
            not isinstance(permission_values, list)
            or not permission_values
            or any(
                not isinstance(permission, str)
                or permission not in ALLOWED_PERMISSIONS
                for permission in permission_values
            )
        ):
            raise RuntimeError(
                f"Bearer-token entry at index {index} must have one or more valid "
                "permissions."
            )

        tokens.append(
            BearerToken(
                value=value,
                valid_from=valid_from,
                valid_until=valid_until,
                permissions=frozenset(permission_values),
            )
        )

    if not tokens:
        raise RuntimeError("Bearer-token file must contain at least one token.")
    return tuple(tokens)

# Our list of valid bearer tokens
BEARER_TOKENS = load_bearer_tokens(
    Path(__file__).with_name("valid_bearer_tokens.json")
)

# Our registered MCP applications
quotes_app = quotes_mcp.http_app(path="/mcp")
database_app = db_mcp.http_app(path="/mcp")

# Middleware handling bearer token presence and validity
class BearerTokenMiddleware:
    def __init__(self, app: ASGIApp, tokens: tuple[BearerToken, ...]) -> None:
        self.app = app
        self.tokens = tokens

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, detail: str) -> None:
        response = JSONResponse(
            {"detail": detail},
            status_code=401,
        )
        await response(scope, receive, send)

    # Middleware needs to implement a function like this one
    # This layer of middleware is responsible for validation of permissions
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # match permissions to path or path prefix 
        # if path starts with /database then the permission is DATABASE_PERM
        path = scope["path"]
        required_permission = next(
            (
                permission
                for prefix, permission in MCP_PATH_PERMISSIONS.items()
                if path == prefix or path.startswith(f"{prefix}/")
            ),
            None,
        )
        # if permissions are not required - just allow to go to next middleware
        if required_permission is None:
            await self.app(scope, receive, send)
            return

        # Permissions are required - we need to extract the bearer token  authorization: bearer 7q3kkzxcudf3
        authorization = Headers(scope=scope).get("authorization", "")
        if not authorization:
            await self._reject(scope, receive, send, "missing bearer token")
            return

        scheme, separator, supplied_value = authorization.partition(" ")
        supplied_value = supplied_value.strip()
        if scheme.lower() != "bearer" or not separator or not supplied_value:
            await self._reject(scope, receive, send, "invalid bearer token")
            return

        # find matching token read previously form the json file
        token = next(
            (
                candidate
                for candidate in self.tokens
                if secrets.compare_digest(supplied_value, candidate.value)
            ),
            None,
        )
        # if no such token - reject (not pass to the next layer but reject!)
        if token is None:
            await self._reject(scope, receive, send, "invalid bearer token")
            return

        # check if the token is valid and if not - give additional info about the reason of rejection
        today = date.today()
        if today < token.valid_from:
            await self._reject(scope, receive, send, "bearer token is not yet valid")
            return
        if today > token.valid_until:
            await self._reject(scope, receive, send, "bearer token expired")
            return
        if required_permission not in token.permissions:
            await self._reject(
                scope, receive, send, "bearer token does not have permission"
            )
            return

        # if everything is ok - pass to the next layer
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(quotes_app.lifespan(_app))
        await stack.enter_async_context(database_app.lifespan(_app))
        yield


app = FastAPI(
    title="MCP API",
    description="FastAPI application hosting the Random Quotes and Database MCP servers.",
    lifespan=lifespan,
)
app.mount("/random_quotes", quotes_app)
app.mount("/database", database_app)
app.add_middleware(BearerTokenMiddleware, tokens=BEARER_TOKENS)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)