import json
import logging
import os
import tempfile
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI
from fastmcp.server.auth.providers.github import GitHubProvider
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from database import mcp as db_mcp
from random_quotes import mcp as quotes_mcp

# Permissions required to access the MCP endpoints (could be moved to config file)
# Environment loadaing and loggin initialization
PERMISSIONS = {"DATABASES_PERM", "RANDOM_QUOTES_PERM"}
MCP_PATHS = {
    "/database": "DATABASES_PERM",
    "/random_quotes": "RANDOM_QUOTES_PERM",
}
PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("mcp.auth")

# class to filter sensitive information from logs
class QueryStringRedactionFilter(logging.Filter):
    """Remove URL query parameters from HTTP logs to avoid exposing OAuth codes or state."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            record.args = tuple(
                self._redact(value) for value in record.args
            )
        return True

    @staticmethod
    def _redact(value: Any) -> Any:
        if isinstance(value, str):
            if "?" not in value:
                return value
            parsed = urlsplit(value)
            if parsed.scheme and parsed.netloc:
                return parsed._replace(query="", fragment="").geturl()
            return parsed.path
        query = getattr(value, "query", None)
        copy_with = getattr(value, "copy_with", None)
        if query and callable(copy_with):
            return copy_with(query=None, fragment=None)
        return value

# Attaching the filter to the loggers
for logger_name in ("uvicorn.access", "httpx2"):
    logging.getLogger(logger_name).addFilter(QueryStringRedactionFilter())

# Reading and validating environment variables
AUTO_REGISTER_VALUE = os.environ.get("AUTO_REGISTER", "false").strip().lower()
if AUTO_REGISTER_VALUE not in {"true", "false"}:
    raise RuntimeError("AUTO_REGISTER must be either true or false.")
AUTO_REGISTER = AUTO_REGISTER_VALUE == "true"

def _required_environment_variable(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Set {name} in the environment or local .env file.")
    return value


def _required_secret(name: str) -> str:
    value = _required_environment_variable(name)
    if len(value) < 32:
        raise RuntimeError(f"{name} must be at least 32 characters long.")
    return value


GITHUB_CLIENT_ID = _required_environment_variable("GITHUB_CLIENT_ID")
GITHUB_CLIENT_SECRET = _required_environment_variable("GITHUB_CLIENT_SECRET")
PUBLIC_BASE_URL = _required_environment_variable("PUBLIC_BASE_URL").rstrip("/")
_public_url = urlsplit(PUBLIC_BASE_URL)
if (
    _public_url.scheme not in {"http", "https"}
    or not _public_url.netloc
    or _public_url.username
    or _public_url.password
    or _public_url.path
    or _public_url.query
    or _public_url.fragment
):
    raise RuntimeError("PUBLIC_BASE_URL must be an absolute origin without a path.")
GITHUB_REDIRECT_URI = os.environ.get(
    "GITHUB_REDIRECT_URI", f"{PUBLIC_BASE_URL}/auth/callback"
)
_callback_url = urlsplit(GITHUB_REDIRECT_URI)
if (
    _callback_url.scheme not in {"http", "https"}
    or not _callback_url.netloc
    or _callback_url.username
    or _callback_url.password
    or not _callback_url.path.startswith("/")
    or _callback_url.query
    or _callback_url.fragment
):
    raise RuntimeError("GITHUB_REDIRECT_URI must be an absolute callback URL.")
if (
    _callback_url.scheme != _public_url.scheme
    or _callback_url.netloc != _public_url.netloc
):
    raise RuntimeError(
        "GITHUB_REDIRECT_URI and PUBLIC_BASE_URL must use the same scheme and host."
    )
JWT_SECRET = _required_secret("JWT_SECRET")

USERS_CONFIG_PATH = Path(
    os.environ.get("USERS_CONFIG_FILE", PROJECT_DIR / "users.json")
)
if not USERS_CONFIG_PATH.is_absolute():
    USERS_CONFIG_PATH = PROJECT_DIR / USERS_CONFIG_PATH
_USERS_CONFIG_LOCK = Lock()

# class represets a user with access - this could be a record
@dataclass(frozen=True)
class UserAccess:
    github_id: int
    username: str
    permissions: frozenset[str]

# loading and validating users from json file
def _load_users() -> dict[int, UserAccess]:
    try:
        with USERS_CONFIG_PATH.open(encoding="utf-8") as users_file:
            config: Any = json.load(users_file)
    except FileNotFoundError as error:
        raise RuntimeError(
            f"User access file does not exist: {USERS_CONFIG_PATH}"
        ) from error
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"User access file is not valid JSON: {USERS_CONFIG_PATH}"
        ) from error

    if not isinstance(config, dict) or not isinstance(config.get("users"), list):
        raise RuntimeError("User access file must contain a 'users' array.")

    users: dict[int, UserAccess] = {}
    for entry in config["users"]:
        if not isinstance(entry, dict):
            raise RuntimeError("Each item in the users array must be an object.")
        github_id = entry.get("github_id")
        username = entry.get("username")
        permissions = entry.get("permissions")
        if type(github_id) is not int or not isinstance(username, str) or not username:
            raise RuntimeError(
                "Each user requires an integer github_id and non-empty username."
            )
        if (
            not isinstance(permissions, list)
            or any(not isinstance(permission, str) for permission in permissions)
            or not set(permissions).issubset(PERMISSIONS)
        ):
            raise RuntimeError(
                f"User {github_id} permissions must be a list containing only "
                f"{', '.join(sorted(PERMISSIONS))}."
            )
        if github_id in users:
            raise RuntimeError(f"Duplicate GitHub user ID in access file: {github_id}")
        users[github_id] = UserAccess(
            github_id=github_id,
            username=username,
            permissions=frozenset(permissions),
        )
    return users

# funtion to register a new user and grant access to  RANDOM_QUOTES MCP
def _register_user_for_quotes(github_id: int, username: str) -> UserAccess:
    with _USERS_CONFIG_LOCK:
        existing_user = _load_users().get(github_id)
        if existing_user is not None:
            return existing_user

        try:
            with USERS_CONFIG_PATH.open(encoding="utf-8") as users_file:
                config = json.load(users_file)
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(
                f"Could not read user access file: {USERS_CONFIG_PATH}"
            ) from error

        if not isinstance(config, dict) or not isinstance(config.get("users"), list):
            raise RuntimeError("User access file must contain a 'users' array.")

        config["users"].append(
            {
                "github_id": github_id,
                "username": username,
                "permissions": ["RANDOM_QUOTES_PERM"],
            }
        )

        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=USERS_CONFIG_PATH.parent,
                delete=False,
            ) as users_file:
                temporary_path = users_file.name
                json.dump(config, users_file, indent=2)
                users_file.write("\n")
                users_file.flush()
                os.fsync(users_file.fileno())
            os.replace(temporary_path, USERS_CONFIG_PATH)
        except OSError as error:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass
            raise RuntimeError(
                f"Could not update user access file: {USERS_CONFIG_PATH}"
            ) from error

        return UserAccess(
            github_id=github_id,
            username=username,
            permissions=frozenset({"RANDOM_QUOTES_PERM"}),
        )

# Specialized GitHubProvider allowing to authorize requests depending on path prefix
class MCPGitHubProvider(GitHubProvider):
    def __init__(self) -> None:
        super().__init__(
            client_id=GITHUB_CLIENT_ID,
            client_secret=GITHUB_CLIENT_SECRET,
            base_url=PUBLIC_BASE_URL,
            redirect_path=_callback_url.path,
            required_scopes=["read:user"],
            jwt_signing_key=JWT_SECRET,
        )
        self._mcp_resources = {
            resource.rstrip("/")
            for prefix in MCP_PATHS
            for resource in (
                f"{PUBLIC_BASE_URL}{prefix}/mcp".rstrip("/"),
                f"{PUBLIC_BASE_URL}{prefix}".rstrip("/") + "/",
            )
        }


    # replace path with subpath and authorize access to it
    async def authorize(
        self,
        client: OAuthClientInformationFull,
        params: AuthorizationParams,
    ) -> str:
        requested_resource = (
            str(params.resource).rstrip("/") if params.resource else None
        )
        if requested_resource in self._mcp_resources:
            params = params.model_copy(update={"resource": str(self._resource_url)})
        return await super().authorize(client, params)


github_auth = MCPGitHubProvider()

quotes_app = quotes_mcp.http_app(path="/mcp", transport="streamable-http")
database_app = db_mcp.http_app(path="/mcp", transport="streamable-http")

# map the path with the permission
def _required_permission(path: str) -> str | None:
    for prefix, permission in MCP_PATHS.items():
        if path == prefix or path.startswith(f"{prefix}/"):
            return permission
    return None

# Middleware layer for logging
class ProtocolTraceMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    # filtering the request and response to log the trace of the OAuth protocol
    # standard method which needs to be implemented for the middleware to work
    # This Middleware goal is logging
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        trace = _protocol_trace(scope)
        if trace is not None:
            event, role = trace
            logger.info(
                "OAuth trace [%s] request %s %s; %s",
                event,
                scope["method"],
                scope["path"],
                role,
            )
        response_status: int | None = None

        async def log_response(message: dict[str, Any]) -> None:
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = message["status"]
                response_event, response_role = _protocol_response_trace(
                    scope, response_status
                )
                if response_event is not None:
                    logger.info(
                        "OAuth trace [%s] response %s %s; %s",
                        response_event,
                        response_status,
                        scope["path"],
                        response_role,
                    )
            await send(message)

        await self.app(scope, receive, log_response)

# The OAuth protocol uses different standard endpoints in adequate order
# Depending on the phase of authentication/authorization the log will
# be described using adequate letter and description.
def _protocol_trace(scope: Scope) -> tuple[str, str] | None:
    path = scope["path"]
    if path.startswith("/.well-known/oauth-"):
        return "B", "MCP client -> OAuth metadata server"
    if path == "/register":
        return "C", "MCP client -> OAuth authorization server"
    if path == "/authorize":
        return "D", "Browser -> OAuth authorization server"
    if path == "/consent":
        return "E", "Browser -> OAuth authorization server"
    if path == _callback_url.path:
        return "F", "Browser -> application callback (redirect initiated by GitHub)"
    if path == "/token":
        return "H", "MCP client -> OAuth authorization server"
    if _required_permission(path) is not None:
        return "MCP", "MCP client -> protected MCP endpoint"
    return None


def _protocol_response_trace(
    scope: Scope,
    status_code: int,
) -> tuple[str | None, str]:
    path = scope["path"]
    method = scope["method"]
    role = "application -> requesting client"
    if path == _callback_url.path and status_code in {302, 303, 307, 308}:
        return "G", "application -> browser, redirect to MCP client's callback"
    if _required_permission(path) is not None:
        if status_code == 401:
            return "A", "MCP resource server -> MCP client, OAuth challenge"
        if status_code == 403:
            return "ACL", "MCP resource server -> MCP client, permission denied"
        if status_code == 202:
            return "K", "MCP resource server -> MCP client, accepted notification"
        if method == "GET" and status_code == 200:
            return "L", "MCP resource server -> MCP client, stream opened"
        if status_code == 200:
            return "J", "MCP resource server -> MCP client, MCP response"
    event, _ = _protocol_trace(scope) or ("", role)
    return (event or None), role

# Middleware layer for authorization
class MCPAuthorizationMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    # filtering the request and response to log the trace of the OAuth protocol
    # standard method which needs to be implemented for the middleware to work
    # This Middleware goal is authorization
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        permission = _required_permission(scope["path"])
        if permission is None:
            await self.app(scope, receive, send)
            return

        # Get the authorization header
        authorization = Headers(scope=scope).get("authorization", "")
        scheme, separator, bearer_token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not bearer_token:
            await self._reject(scope, receive, send, 401, "Bearer token required")
            return

        logger.info(
            "OAuth trace [I] GitHub token verification started for %s; "
            "application -> GitHub API",
            scope["path"],
        )
        verification_result = "error"
        try:
            access_token = await github_auth.verify_token(bearer_token)
            verification_result = "valid" if access_token is not None else "invalid"
        finally:
            logger.info(
                "OAuth trace [I] GitHub token verification %s for %s; "
                "application -> GitHub API",
                verification_result,
                scope["path"],
            )
        if access_token is None:
            logger.info("Invalid or expired MCP token rejected for %s", scope["path"])
            await self._reject(scope, receive, send, 401, "Invalid or expired token")
            return

        try:
            github_id = int(access_token.subject or "")
        except ValueError:
            await self._reject(scope, receive, send, 401, "Invalid token claims")
            return

        user = _load_users().get(github_id)
        if user is None and AUTO_REGISTER:
            username = access_token.claims.get("login")
            if isinstance(username, str) and username:
                user = _register_user_for_quotes(github_id, username)
                logger.info(
                    "Auto-registered GitHub user %s (%s) with RANDOM_QUOTES_PERM",
                    username,
                    github_id,
                )
        if user is None or permission not in user.permissions:
            logger.warning(
                "MCP authorization denied for GitHub user %s on %s",
                github_id,
                scope["path"],
            )
            await self._reject(scope, receive, send, 403, "Permission denied")
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(
        scope: Scope,
        receive: Receive,
        send: Send,
        status_code: int,
        detail: str,
    ) -> None:
        headers = None
        if status_code == 401:
            resource_prefix = next(
                prefix
                for prefix in MCP_PATHS
                if scope["path"] == prefix or scope["path"].startswith(f"{prefix}/")
            )
            metadata_url = (
                f"{PUBLIC_BASE_URL}/.well-known/oauth-protected-resource"
                f"{resource_prefix}/mcp"
            )
            headers = {"WWW-Authenticate": f'Bearer resource_metadata="{metadata_url}"'}
        response = JSONResponse(
            {"detail": detail},
            status_code=status_code,
            headers=headers,
        )
        await response(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(quotes_app.lifespan(_app))
        await stack.enter_async_context(database_app.lifespan(_app))
        yield


app = FastAPI(
    title="MCP API",
    description="FastAPI application hosting permission-protected MCP servers.",
    lifespan=lifespan,
)
app.add_middleware(MCPAuthorizationMiddleware)
app.add_middleware(ProtocolTraceMiddleware)
app.router.routes.extend(github_auth.get_routes())


def _protected_resource_metadata(resource_path: str) -> dict[str, Any]:
    return {
        "resource": f"{PUBLIC_BASE_URL}{resource_path}",
        "authorization_servers": [str(github_auth.issuer_url)],
        "bearer_methods_supported": ["header"],
    }


def _add_resource_metadata_route(metadata_path: str, resource_path: str) -> None:
    async def endpoint() -> JSONResponse:
        return JSONResponse(_protected_resource_metadata(resource_path))

    app.add_api_route(
        metadata_path,
        endpoint,
        methods=["GET"],
        include_in_schema=False,
    )


for metadata_path, resource_path in (
    ("/.well-known/oauth-protected-resource/random_quotes/mcp", "/random_quotes/mcp"),
    ("/.well-known/oauth-protected-resource/database/mcp", "/database/mcp"),
    ("/.well-known/oauth-protected-resource/random_quotes", "/random_quotes/"),
    ("/.well-known/oauth-protected-resource/random_quotes/", "/random_quotes/"),
    ("/.well-known/oauth-protected-resource/database", "/database/"),
    ("/.well-known/oauth-protected-resource/database/", "/database/"),
):
    _add_resource_metadata_route(metadata_path, resource_path)

app.mount("/random_quotes", quotes_app)
app.mount("/database", database_app)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
