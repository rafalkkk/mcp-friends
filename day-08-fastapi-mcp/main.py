# main.py
from contextlib import AsyncExitStack, asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI

from database import mcp as db_mcp
from random_quotes import mcp as quotes_mcp

quotes_app = quotes_mcp.http_app(path="/mcp")
database_app = db_mcp.http_app(path="/mcp")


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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)