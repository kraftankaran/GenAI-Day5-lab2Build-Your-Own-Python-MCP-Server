import asyncio

import sys

from mcp import ClientSession, StdioServerParameters

from mcp.client.stdio import stdio_client

# ── SERVER PARAMETERS ───────────────────────────────────────

# We tell the client HOW to start the server — as a subprocess.

# The client launches the server, connects via stdio, and sends

# JSON messages to it. The server never needs to be started manually.

server_params = StdioServerParameters(

    command="python",                      # Run Python

    args=["sigma_mcp_server.py"],          # With this script

    env=None                               # Inherit current environment

)


async def run_client_demo():

    """

    Demonstrates connecting to the MCP server and calling each tool.

    """

    print("\n" + "="*60)

    print("  SIGMA DATATECH MCP CLIENT DEMO")

    print("="*60)

    # stdio_client() starts the server as a subprocess and opens

    # a communication channel (stdin/stdout pipes)

    async with stdio_client(server_params) as (read, write):

        async with ClientSession(read, write) as session:

            # Step 1: Initialise the connection

            # This is the MCP handshake — client and server exchange

            # capabilities (like an HTTP OPTIONS request)

            await session.initialize()

            print("\n[Connected] MCP handshake complete.")

            # Step 2: List available tools

            # Ask the server "what can you do?"

            tools_response = await session.list_tools()

            print(f"\n[Tools Available] The server offers {len(tools_response.tools)} tools:")

            for tool in tools_response.tools:

                print(f"  • {tool.name}: {tool.description[:60]}...")

            # Step 3: Call get_row_count

            print("\n" + "─"*40)

            print("[Calling] get_row_count for FACT_TRANSACTIONS")

            result1 = await session.call_tool(

                "get_row_count",

                {"table_name": "FACT_TRANSACTIONS"}

            )

            print(f"[Result] {result1.content[0].text}")

            # Step 4: Call get_row_count for DIM_MERCHANT

            print("\n" + "─"*40)

            print("[Calling] get_row_count for DIM_MERCHANT")

            result2 = await session.call_tool(

                "get_row_count",

                {"table_name": "DIM_MERCHANT"}

            )

            print(f"[Result] {result2.content[0].text}")

            # Step 5: Call run_sql with a custom query

            print("\n" + "─"*40)

            print("[Calling] run_sql — failed transactions by payment method")

            result3 = await session.call_tool(

                "run_sql",

                {

                    "sql": """

                        SELECT PAYMENT_METHOD, COUNT(*) AS FAILED_COUNT

                        FROM FACT_TRANSACTIONS

                        WHERE STATUS = 'FAILED'

                        GROUP BY PAYMENT_METHOD

                        ORDER BY FAILED_COUNT DESC

                    """

                }

            )

            print(f"[Result]\n{result3.content[0].text}")

            # Step 6: Call get_merchant_summary

            print("\n" + "─"*40)

            print("[Calling] get_merchant_summary — top 3 merchants")

            result4 = await session.call_tool(

                "get_merchant_summary",

                {"limit": 3}

            )

            print(f"[Result]\n{result4.content[0].text}")

    print("\n[Disconnected] MCP session closed cleanly.")

    print("="*60)


if __name__ == "__main__":

    asyncio.run(run_client_demo())
