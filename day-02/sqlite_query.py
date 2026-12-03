import argparse
import sqlite3
import sys

parser = argparse.ArgumentParser(description="Run a query against a SQLite database.")
parser.add_argument("db", help="path to database file")
parser.add_argument("query", help="SQL query")
parser.add_argument("limit", type=int, help="number of rows to return")
args = parser.parse_args()

try:
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    cur = conn.execute(args.query)
    rows = cur.fetchmany(args.limit) if cur.description else []
    if cur.description:
        print("\t".join(c[0] for c in cur.description))
    for row in rows:
        print("\t".join(str(v) for v in row))
    print(f"Rows returned: {len(rows)}")
except sqlite3.Error as e:
    print(f"Error: {e}")
    sys.exit(1)
