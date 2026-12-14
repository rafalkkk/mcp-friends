# How to serve two HTTP MCP in one server

Merge 07-stdio-database to 09-http-random-quotes

## First adapt database mcp to run on HTTP


In __init__.py change:

```python
def main() -> None:
    mcp.run(transport="stdio")
```
to

```python
def main() -> None:
    mcp.run(transport="streamable-http")
```

and in server.py:


```python
mcp = FastMCP("Wizard Shop Database", port=10102, host="0.0.0.0")
```

As in the pyproject.toml we currently have only definition of script "random-quotes" we need to add here also the adequate line for databases:

```toml
[project.scripts]
random-quotes = "random_quotes:main"
database = "database:main"
```


Run the server:

```bash
uv run random-quotes
```

or 

```bash
uv run database
```

Note:
- make sure you are NOT using mcp or mcp.fastmcp. You need to use fastmcp 
- initially fastmcp was developed by The Perfect Team developed FastMCP 1.0
- next they agreed to embedd it into official Antropic library MCP as MCP.FastMCP, but this is the old version of FastMCP
- after it they developed the product as FastMCP 2.0
- change in major version number means that we dont have backward compability between versions!

Add main.py file in root folder
- import the other two mcp objects changing their names
- create a new one MCP server
- mount the other two mcp servers into separate namespaces
- run the new MCP server (the other two will not be started by themselves)

Test using MCP inspector

```bash
npx @modelcontextprotocol/inspector
```
