from contextlib import closing
import sqlite3
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from permissions import requires

DATABASE_PATH = Path(__file__).resolve().parents[3] / "wizard_shop.db"
MAX_ROW_LIMIT = 1000

mcp = FastMCP("Wizard Shop Database")


def _authorize_read_only(
    action: int,
    argument1: str | None,
    argument2: str | None,
    _database_name: str | None,
    _trigger_name: str | None,
) -> int:
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
    if action in allowed_actions:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and argument1 == "table_info":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _connect_database() -> sqlite3.Connection:
    if not DATABASE_PATH.is_file():
        raise ToolError(f"Database file does not exist: {DATABASE_PATH}")

    try:
        connection = sqlite3.connect(f"{DATABASE_PATH.as_uri()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.set_authorizer(_authorize_read_only)
        return connection
    except sqlite3.Error as error:
        raise ToolError(f"Could not open database: {error}") from error


@mcp.tool(auth=requires("DATABASES_PERM"))
def list_tables() -> list[str]:
    """List the tables available in the Wizard Shop database."""
    try:
        with closing(_connect_database()) as connection:
            rows = connection.execute(
                """
                SELECT name
                FROM sqlite_schema
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()
            return [row["name"] for row in rows]
    except sqlite3.Error as error:
        raise ToolError(f"Could not list database tables: {error}") from error


@mcp.tool(auth=requires("DATABASES_PERM"))
def describe_table(table_name: str) -> list[dict[str, Any]]:
    """Return column names, types, and constraints for a table."""
    try:
        with closing(_connect_database()) as connection:
            exists = connection.execute(
                """
                SELECT 1
                FROM sqlite_schema
                WHERE type = 'table' AND name = ?
                """,
                (table_name,),
            ).fetchone()
            if exists is None:
                available = connection.execute(
                    """
                    SELECT name
                    FROM sqlite_schema
                    WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                    ORDER BY name
                    """
                ).fetchall()
                names = ", ".join(row["name"] for row in available)
                raise ToolError(
                    f"Unknown table {table_name!r}. Available tables: {names}"
                )

            quoted_table_name = table_name.replace('"', '""')
            columns = connection.execute(
                f'PRAGMA table_info("{quoted_table_name}")'
            ).fetchall()
            return [
                {
                    "name": column["name"],
                    "type": column["type"],
                    "not_null": bool(column["notnull"]),
                    "default": column["dflt_value"],
                    "primary_key": bool(column["pk"]),
                }
                for column in columns
            ]
    except sqlite3.Error as error:
        raise ToolError(f"Could not describe table {table_name!r}: {error}") from error


@mcp.tool(auth=requires("DATABASES_PERM"))
def query_database(query: str, limit: int = 100) -> dict[str, Any]:
    """Run a read-only SQL query and return at most `limit` rows."""
    if not 0 <= limit <= MAX_ROW_LIMIT:
        raise ToolError(f"Row limit must be between 0 and {MAX_ROW_LIMIT}.")

    try:
        with closing(_connect_database()) as connection:
            cursor = connection.execute(query)
            if cursor.description is None:
                raise ToolError("The query must return rows; use a SELECT query.")
            columns = [column[0] for column in cursor.description]
            rows = [
                {column: value for column, value in zip(columns, row)}
                for row in cursor.fetchmany(limit)
            ]
            return {"columns": columns, "rows": rows, "row_count": len(rows)}
    except sqlite3.Error as error:
        raise ToolError(f"Database query failed: {error}") from error
