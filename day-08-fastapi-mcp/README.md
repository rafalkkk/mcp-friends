# Adding FastAPI layer to MCP

Basing on 09-http-2-mcp

Load the MCP defined in modules

```python
from database import mcp as db_mcp
from random_quotes import mcp as quotes_mcp
```

Get the rerefence to http app bound to /mcp endpoint

```python
quotes_app = quotes_mcp.http_app(path="/mcp")
database_app = db_mcp.http_app(path="/mcp")
```

Define dependency of lifetime of API application to the lifetime of the both MCP applications
Lifetime = how long the application runs. API should run as long as the serviced MCPs

```python
@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(quotes_app.lifespan(_app))
        await stack.enter_async_context(database_app.lifespan(_app))
        yield
```

Create FastAPI and mount MCPs to endpoints of it

```python
app = FastAPI(
    title="MCP API",
    description="FastAPI application hosting the Random Quotes and Database MCP servers.",
    lifespan=lifespan,
)
app.mount("/random_quotes", quotes_app)
app.mount("/database", database_app)
```

Run it!

```python
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
```


## Test using MCP inspector

```bash
npx @modelcontextprotocol/inspector
```


## Add in VSC

```json
{
	"mcpServers": {
		"random-quotes-api": {
		"type": "http",
		"url": "http://127.0.0.1:8000/random_quotes/mcp"
		},
		"database-api": {
		"type": "http",
		"url": "http://127.0.0.1:8000/database/mcp"
		}
	}
}
```