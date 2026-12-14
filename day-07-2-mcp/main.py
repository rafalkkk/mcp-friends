# main.py
from fastmcp import FastMCP

# Each of our servers creates mcp object. We can import it and change variable name to avoid conflicts.
from random_quotes import mcp as quotes_mcp
from database import mcp as db_mcp

# Now, we can create the manin consolidating MCP (3rd mcp to embedd the other 2)
main_mcp = FastMCP("MergerMCP")

# The imported mcp objects can now be mounted into the main_mcp
# To avoid conflicts they will have separate namespaces.
main_mcp.mount(db_mcp, namespace="db")
main_mcp.mount(quotes_mcp, namespace="quotes")

if __name__ == "__main__":
    # Run this main_mcp server
    main_mcp.run(transport="streamable-http", host="0.0.0.0", port=10100)