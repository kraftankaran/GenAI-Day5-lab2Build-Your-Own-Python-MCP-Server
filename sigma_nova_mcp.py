import asyncio
import boto3
import json

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

bedrock = boto3.client('bedrock-runtime', region_name='us-east-1')
MODEL_ID = 'amazon.nova-lite-v1:0'

server_params = StdioServerParameters(
    command="python",
    args=["sigma_mcp_server.py"],
    env=None
)


def mcp_tools_to_bedrock_format(mcp_tools) -> list:
    """
    Converts MCP tool definitions to the Bedrock Converse API toolSpec format.
    MCP and Bedrock both use JSON Schema for tool definitions,
    but they wrap them differently.
    """
    bedrock_tools = []
    for tool in mcp_tools:
        bedrock_tools.append({
            "toolSpec": {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": {
                    "json": tool.inputSchema
                }
            }
        })
    return bedrock_tools


async def ask_with_mcp(question: str):
    """
    Full flow:
    1. Connect to MCP server
    2. Get tool list from MCP server
    3. Send question + tools to Nova Lite
    4. Nova requests tool(s) → route via MCP server to Snowflake
    5. Send results back to Nova for final answer
    6. Loop until Nova gives end_turn
    """
    print(f"\n{'='*60}")
    print(f"QUESTION: {question}")
    print(f"{'='*60}")

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # Get tools from MCP server
            mcp_tool_list = await session.list_tools()
            bedrock_tools = mcp_tools_to_bedrock_format(mcp_tool_list.tools)
            print(f"[MCP] Connected. {len(bedrock_tools)} tools available.")

            messages = [
                {"role": "user", "content": [{"text": question}]}
            ]

            # Loop until Nova stops requesting tools
            while True:
                response = bedrock.converse(
                    modelId=MODEL_ID,
                    system=[{"text": (
                        "You are the Sigma DataTech Data Assistant. "
                        "Use the available tools to answer questions with real data. "
                        "Never guess or estimate numbers."
                    )}],
                    messages=messages,
                    toolConfig={"tools": bedrock_tools}
                )

                stop_reason = response["stopReason"]
                assistant_msg = response["output"]["message"]
                messages.append(assistant_msg)

                # Nova is done — print final answer
                if stop_reason == "end_turn":
                    final = assistant_msg["content"][0]["text"]
                    print(f"\n NOVA ANSWER: {final}")
                    break

                # Nova wants tools — handle ALL of them in one round
                if stop_reason == "tool_use":
                    tool_use_blocks = [
                        block["toolUse"]
                        for block in assistant_msg["content"]
                        if "toolUse" in block
                    ]

                    tool_results = []
                    for tool_use in tool_use_blocks:
                        print(f"[Nova] Requesting tool : {tool_use['name']}")
                        print(f"[Nova] Arguments       : {json.dumps(tool_use['input'])}")

                        # Call via MCP server — this hits Snowflake
                        mcp_result = await session.call_tool(
                            tool_use["name"],
                            tool_use["input"]
                        )
                        tool_result_text = mcp_result.content[0].text
                        print(f"[MCP]  Result          : {tool_result_text}")

                        tool_results.append({
                            "toolResult": {
                                "toolUseId": tool_use["toolUseId"],
                                "content": [{"text": tool_result_text}]
                            }
                        })

                    # Send ALL results back in ONE user message
                    messages.append({
                        "role": "user",
                        "content": tool_results
                    })
                    continue  # Loop back for Nova's next response

                print(f"Unexpected stop reason: {stop_reason}")
                break


# ── INTERACTIVE MODE ─────────────────────────────────────────
async def main():
    print("\n" + "="*60)
    print("  SIGMA DATATECH — Nova + MCP Assistant")
    print("  Powered by Amazon Nova Lite + MCP + Snowflake")
    print("  Type 'exit' to quit")
    print("="*60 + "\n")

    while True:
        try:
            question = input("Ask me anything about Sigma DataTech data:\n> ").strip()

            if question.lower() in ("exit", "quit", "bye"):
                print("Goodbye! Data is power.")
                break

            if not question:
                continue

            await ask_with_mcp(question)
            print("\n" + "─"*60)

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break


if __name__ == "__main__":
    asyncio.run(main())