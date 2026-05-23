import asyncio
import json
import re
import snowflake.connector
import sys

from mcp.server import Server
from mcp.server.stdio import stdio_server
import mcp.types as types

# ── CONFIGURATION ──────────────────────────────────────────
SNOWFLAKE_CONFIG = {
    "user":      "Karan",
    "password":  "Karan@7018494804",
    "account":   "BYYVRTS-UR52615",
    "database":  "SIGMA_DE",
    "schema":    "PUBLIC",
    "warehouse": "COMPUTE_WH"
}

# ── SECURITY: Only these tables are allowed in any query ───
ALLOWED_TABLES = {"FACT_TRANSACTIONS", "DIM_MERCHANT"}

# ── CREATE THE SERVER ───────────────────────────────────────
app = Server("sigma-datatech-snowflake")


# ── SAFE LOGGING ────────────────────────────────────────────
def log(message: str):
    """Always log to stderr — never stdout (corrupts MCP protocol)."""
    print(f"[SigmaMCPServer] {message}", file=sys.stderr)

log("Server module loaded. Waiting for client connection...")


# ── SNOWFLAKE HELPER ────────────────────────────────────────
def run_snowflake_query(sql: str) -> list:
    log(f"Executing SQL: {sql[:80]}...")
    conn = snowflake.connector.connect(**SNOWFLAKE_CONFIG)
    cursor = conn.cursor()
    try:
        cursor.execute(sql)
        rows = cursor.fetchall()
        log(f"Query returned {len(rows)} rows.")
        return rows
    finally:
        cursor.close()
        conn.close()


# ── TOOL REGISTRY ───────────────────────────────────────────
@app.list_tools()
async def list_tools() -> list[types.Tool]:
    log("Client requested tool list.")
    return [
        types.Tool(
            name="get_row_count",
            description=(
                "Returns the total number of rows in a Sigma DataTech "
                "Snowflake table. Use for questions about record counts, "
                "row counts, or how many entries exist in a table."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "Table name in uppercase. E.g. FACT_TRANSACTIONS"
                    }
                },
                "required": ["table_name"]
            }
        ),
        types.Tool(
            name="run_sql",
            description=(
                "Executes a custom SELECT query against the Sigma DataTech "
                "Snowflake warehouse and returns the results. "
                "Use this for specific data questions that need a custom query. "
                "Only SELECT statements are allowed — no INSERT, UPDATE, DELETE. "
                "Only tables FACT_TRANSACTIONS and DIM_MERCHANT are permitted."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": (
                            "A valid Snowflake SQL SELECT statement. "
                            "Tables available: FACT_TRANSACTIONS, DIM_MERCHANT. "
                            "Do not include semicolons."
                        )
                    }
                },
                "required": ["sql"]
            }
        ),
        types.Tool(
            name="get_merchant_summary",
            description=(
                "Returns a summary of transaction activity grouped by merchant, "
                "including total transactions, completed count, failed count, "
                "and total revenue. Use for merchant performance questions."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Number of top merchants to return. Default is 5."
                    }
                },
                "required": []
            }
        ),
        types.Tool(
            name="get_table_schema",
            description=(
                "Returns the column names and data types for a given table. "
                "Use this when the user asks about table structure, "
                "available columns, or what fields exist in a table."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "Table name in uppercase. E.g. FACT_TRANSACTIONS"
                    }
                },
                "required": ["table_name"]
            }
        )
    ]


# ── TOOL EXECUTOR ───────────────────────────────────────────
@app.call_tool()
async def call_tool(
    name: str,
    arguments: dict
) -> list[types.TextContent]:
    log(f"Tool called: {name} with args: {json.dumps(arguments)}")

    try:
        # ── Tool 1: get_row_count ──────────────────────────
        if name == "get_row_count":
            table = arguments["table_name"].upper()
            if table not in ALLOWED_TABLES:
                result = f"Table '{table}' not found. Available: {ALLOWED_TABLES}"
            else:
                rows = run_snowflake_query(f"SELECT COUNT(*) FROM {table}")
                count = rows[0][0]
                result = f"{table} contains {count:,} rows."

        # ── Tool 2: run_sql (with security layer) ──────────
        elif name == "run_sql":
            sql = arguments["sql"].strip()

            # Security Check 1 — must be a SELECT statement
            if not sql.upper().startswith("SELECT"):
                result = "Error: Only SELECT statements are permitted."
                log(f"Security: blocked non-SELECT statement.")

            else:
                # Security Check 2 — allow-list table scan
                sql_upper = sql.upper()
                known_keywords = {
                    "SELECT", "FROM", "WHERE", "JOIN", "ON", "AND", "OR",
                    "GROUP", "BY", "ORDER", "LIMIT", "COUNT", "SUM", "AVG",
                    "MAX", "MIN", "CASE", "WHEN", "THEN", "ELSE", "END",
                    "INNER", "LEFT", "RIGHT", "OUTER", "AS", "DISTINCT",
                    "HAVING", "UNION", "ALL", "NOT", "IN", "LIKE", "NULL",
                    "STATUS", "AMOUNT", "TRANSACTION_ID", "MERCHANT_ID",
                    "CUSTOMER_ID", "TRANSACTION_DATE", "PAYMENT_METHOD",
                    "MERCHANT_NAME", "CATEGORY", "CITY", "FAILED",
                    "COMPLETED", "PENDING", "CREDIT_CARD", "DEBIT_CARD",
                    "UPI", "DESC", "ASC", "INT", "VARCHAR", "DATE",
                    "DECIMAL", "CAST", "COALESCE", "NULLIF", "BETWEEN",
                    "PUBLIC", "SIGMA_DE"
                }
                words = set(re.findall(r'\b[A-Z_]{3,}\b', sql_upper))
                suspicious = words - ALLOWED_TABLES - known_keywords

                if suspicious:
                    log(f"Security: suspicious tokens in SQL: {suspicious}")
                    result = (
                        f"Error: Query references unauthorized object(s): {suspicious}. "
                        f"Only these tables are permitted: {ALLOWED_TABLES}"
                    )
                else:
                    rows = run_snowflake_query(sql)
                    if not rows:
                        result = "Query returned no rows."
                    else:
                        result_lines = []
                        for row in rows:
                            result_lines.append(" | ".join(str(v) for v in row))
                        result = "\n".join(result_lines)

        # ── Tool 3: get_merchant_summary ───────────────────
        elif name == "get_merchant_summary":
            limit = arguments.get("limit", 5)
            sql = f"""
                SELECT
                    m.MERCHANT_NAME,
                    m.CATEGORY,
                    COUNT(t.TRANSACTION_ID)                        AS TOTAL_TXNS,
                    SUM(CASE WHEN t.STATUS='COMPLETED' THEN 1 END) AS COMPLETED,
                    SUM(CASE WHEN t.STATUS='FAILED'    THEN 1 END) AS FAILED,
                    SUM(CASE WHEN t.STATUS='COMPLETED'
                             THEN t.AMOUNT ELSE 0 END)             AS REVENUE_USD
                FROM FACT_TRANSACTIONS t
                JOIN DIM_MERCHANT m ON t.MERCHANT_ID = m.MERCHANT_ID
                GROUP BY m.MERCHANT_NAME, m.CATEGORY
                ORDER BY TOTAL_TXNS DESC
                LIMIT {limit}
            """
            rows = run_snowflake_query(sql)
            if not rows:
                result = "No merchant data found."
            else:
                lines = ["MERCHANT | CATEGORY | TOTAL | COMPLETED | FAILED | REVENUE"]
                lines.append("-" * 70)
                for row in rows:
                    lines.append(
                        f"{row[0]} | {row[1]} | {row[2]} | "
                        f"{row[3]} | {row[4]} | ${row[5]:,.2f}"
                    )
                result = "\n".join(lines)

        # ── Tool 4: get_table_schema ───────────────────────
        elif name == "get_table_schema":
            table = arguments["table_name"].upper()
            if table not in ALLOWED_TABLES:
                result = f"Table '{table}' not found. Available: {ALLOWED_TABLES}"
            else:
                rows = run_snowflake_query(f"""
                    SELECT COLUMN_NAME, DATA_TYPE
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_NAME = '{table}'
                    AND TABLE_SCHEMA = 'PUBLIC'
                    ORDER BY ORDINAL_POSITION
                """)
                if not rows:
                    result = f"No schema found for {table}."
                else:
                    lines = [f"Schema for {table}:", "-" * 40]
                    for row in rows:
                        lines.append(f"  {row[0]:<25} {row[1]}")
                    result = "\n".join(lines)

        else:
            result = f"Unknown tool: {name}"

        log(f"Tool {name} completed successfully.")
        return [types.TextContent(type="text", text=result)]

    except Exception as e:
        error_msg = f"Tool {name} failed: {str(e)}"
        log(f"ERROR: {error_msg}")
        return [types.TextContent(type="text", text=error_msg)]


# ── SERVER ENTRY POINT ──────────────────────────────────────
async def main():
    log("Starting MCP server on stdio transport...")
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())

if __name__ == "__main__":
    asyncio.run(main())