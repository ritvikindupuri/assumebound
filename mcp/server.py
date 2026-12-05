#!/usr/bin/env python3
"""AssumeBound MCP Server."""
import os
import json
import asyncio
from typing import Any
import requests
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent


API_URL = os.environ.get('ASSUMEBOUND_API_URL', 'http://localhost:8080')


app = Server("assumebound")


@app.list_tools()
async def list_tools() -> list[Tool]:
    """List available tools."""
    return [
        Tool(
            name="grant_access",
            description="Grant temporary AWS access by assuming a role with specific permissions",
            inputSchema={
                "type": "object",
                "properties": {
                    "tenant_id": {
                        "type": "string",
                        "description": "Tenant identifier"
                    },
                    "identity_token": {
                        "type": "string",
                        "description": "Identity token for authentication"
                    },
                    "actions": {
                        "type": "array",
                        "description": "List of AWS actions to grant",
                        "items": {
                            "type": "object",
                            "properties": {
                                "service": {"type": "string"},
                                "actions": {
                                    "type": "array",
                                    "items": {"type": "string"}
                                }
                            },
                            "required": ["service", "actions"]
                        }
                    },
                    "resources": {
                        "type": "array",
                        "description": "List of AWS resources to grant access to",
                        "items": {
                            "type": "object",
                            "properties": {
                                "resource_type": {"type": "string"},
                                "arns": {
                                    "type": "array",
                                    "items": {"type": "string"}
                                }
                            },
                            "required": ["resource_type", "arns"]
                        }
                    },
                    "ttl": {
                        "type": "integer",
                        "description": "Time-to-live in seconds (900-43200)",
                        "default": 3600
                    },
                    "identity_type": {
                        "type": "string",
                        "description": "Type of identity (github_actions, kubernetes, etc.)",
                        "default": "github_actions"
                    }
                },
                "required": ["tenant_id", "identity_token", "actions", "resources"]
            }
        ),
        Tool(
            name="brokered_action",
            description="Execute an AWS API call through AssumeBound's credential broker",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "Session ID from grant_access"
                    },
                    "service": {
                        "type": "string",
                        "description": "AWS service name (e.g., s3, dynamodb)"
                    },
                    "action": {
                        "type": "string",
                        "description": "API action name (e.g., GetObject, PutItem)"
                    },
                    "parameters": {
                        "type": "object",
                        "description": "API call parameters",
                        "additionalProperties": True
                    }
                },
                "required": ["session_id", "service", "action", "parameters"]
            }
        )
    ]


@app.call_tool()
async def call_tool(name: str, arguments: Any) -> list[TextContent]:
    """Handle tool calls."""
    if name == "grant_access":
        return await grant_access(arguments)
    elif name == "brokered_action":
        return await brokered_action(arguments)
    else:
        raise ValueError(f"Unknown tool: {name}")


async def grant_access(args: dict) -> list[TextContent]:
    """Grant AWS access."""
    try:
        payload = {
            'tenant_id': args['tenant_id'],
            'identity_token': args['identity_token'],
            'identity_type': args.get('identity_type', 'github_actions'),
            'policy_request': {
                'actions': args['actions'],
                'resources': args['resources'],
                'ttl': args.get('ttl', 3600),
            },
        }
        
        response = requests.post(
            f'{API_URL}/v1/credentials',
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
        
        if result.get('status') == 'approval_required':
            message = (
                f"⏳ Approval required\n\n"
                f"Approval ID: {result['approval_id']}\n"
                f"Expires: {result['expires_at']}\n\n"
                f"Please approve this request and retry with the approval token."
            )
        else:
            message = (
                f"✅ Access granted\n\n"
                f"Session ID: {result['session_id']}\n"
                f"Expires: {result['expires_at']}\n"
                f"Mode: {result['credential_mode']}\n"
            )
            
            if result.get('credentials'):
                message += "\n⚠️ Credentials available in mint mode"
        
        return [TextContent(type="text", text=message)]
    
    except requests.HTTPError as e:
        error_msg = f"❌ HTTP Error: {e}"
        if e.response is not None:
            error_msg += f"\n{e.response.text}"
        return [TextContent(type="text", text=error_msg)]
    except Exception as e:
        return [TextContent(type="text", text=f"❌ Error: {str(e)}")]


async def brokered_action(args: dict) -> list[TextContent]:
    """Execute a brokered AWS API call."""
    try:
        payload = {
            'session_id': args['session_id'],
            'service': args['service'],
            'action': args['action'],
            'parameters': args['parameters'],
        }
        
        response = requests.post(
            f'{API_URL}/v1/actions',
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
        
        message = (
            f"✅ Call successful\n\n"
            f"Service: {args['service']}\n"
            f"Action: {args['action']}\n\n"
            f"Result:\n{json.dumps(result.get('result', {}), indent=2)}"
        )
        
        return [TextContent(type="text", text=message)]
    
    except requests.HTTPError as e:
        error_msg = f"❌ HTTP Error: {e}"
        if e.response is not None:
            error_msg += f"\n{e.response.text}"
        return [TextContent(type="text", text=error_msg)]
    except Exception as e:
        return [TextContent(type="text", text=f"❌ Error: {str(e)}")]


async def main():
    """Run the MCP server."""
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options()
        )


if __name__ == "__main__":
    asyncio.run(main())
