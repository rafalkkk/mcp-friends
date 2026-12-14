# FastAPI layer for MCP servers

This project hosts the Random Quotes and Database MCP servers as HTTP apps
under one FastAPI application. This application defines set of permissions
required to access each of MCP tools.

It is a copy of previous exaple with additional layer of Middleware
used in the FastApi model

The MCP applications are mounted at `/random_quotes` and `/database`, so their
HTTP endpoints are `/random_quotes/mcp` and `/database/mcp`.

## Run the server

Start the API from this directory:

```bash
uv run python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

## Bearer-token authentication

At startup the application reads the simulated bearer tokens from
[`valid_bearer_tokens.json`](./valid_bearer_tokens.json). Each entry has an
8-character alphanumeric token, an inclusive validity range (`YYYY-MM-DD`),
and one or more permissions:

```json
{
  "tokens": [
    {
      "token": "q7M2xP9a",
      "valid_from": "2026-01-01",
      "valid_until": "2027-12-31",
      "permissions": ["RANDOM_QUOTES_PERM"]
    }
  ]
}
```

- `RANDOM_QUOTES_PERM` grants access to `/random_quotes/mcp`.
- `DATABASE_PERM` grants access to `/database/mcp`.

The middleware returns HTTP 401 with the reason in the JSON `detail` field:

- No `Authorization` header: `missing bearer token`.
- Unknown or malformed token: `invalid bearer token`.
- Expired token: `bearer token expired`.
- Token not yet valid: `bearer token is not yet valid`.
- Valid token without the MCP's permission: `bearer token does not have permission`.

These are application-managed bearer tokens, not OAuth tokens. The 401
responses intentionally do not include `WWW-Authenticate`, which would cause
MCP clients to start OAuth discovery and look for an authorization server.

The validity dates include both their first and last day, using the server's
local calendar date. Invalid JSON, dates, token lengths, or permissions prevent
the application from starting with a configuration error.

## Configure MCP servers in MCP Inspector:

![Server definition](mcp-inspector-01-server-definition.png)

![Header authentication](mcp-inspector-02-header-auth.png)

## Configure MCP servers in VS Code

Add this configuration to the workspace `.vscode/mcp.json` (or your user MCP
configuration). VS Code sends the configured bearer token to each endpoint:

```json
{
  "servers": {
    "random-quotes-api-auth-bearer": {
      "type": "http",
      "url": "http://127.0.0.1:8000/random_quotes/mcp",
      "headers": {
        "Authorization": "Bearer q7M2xP9a"
      }
    },
    "database-api-auth-bearer": {
      "type": "http",
      "url": "http://127.0.0.1:8000/database/mcp",
      "headers": {
        "Authorization": "Bearer dB8kN3vQ"
      }
    }
  }
}
```

The included tokens are simulated examples for local learning only. For
example, `dB8kN3vQ` expires after `2026-12-31`. Eight-character tokens and
credentials stored in a JSON file are not suitable for production; protect the
file and use stronger credentials and managed secret storage in a real
deployment.

## Test with MCP Inspector

Run the Inspector:

```bash
npx @modelcontextprotocol/inspector
```

Add a Streamable HTTP server with URL
`http://127.0.0.1:8000/random_quotes/mcp` (or
`http://127.0.0.1:8000/database/mcp`), then add this under the server's
**Headers** settings:

```json
{
  "Authorization": "Bearer q7M2xP9a"
}
```

If Inspector still returns 401 and then requests `/token`, clear its saved
OAuth state for this server and disconnect it, then reconnect. Inspector can
prefer a previously acquired OAuth access token over the custom
`Authorization` header. Check the server's **Connection Info** or **OAuth
Settings** to clear that saved state. Confirm the custom header is still set
after reconnecting.

If after 401 status MCP Inspector still tries to connect to other endpoints it is due to
MCP Inspector internal mechanism and there is nothing what can be done about it.
