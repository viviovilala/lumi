"""MCP client integration test against a live Studio API.

Starts the stdio server as a real subprocess, initialises a session, and calls
the tools the way an agent would. Requires a running API + worker:

    STUDIO_API_TOKEN=... python scripts/test_mcp.py

Environment:
    STUDIO_URL        default http://127.0.0.1:8099
    STUDIO_API_TOKEN  required (inherited by the server subprocess)
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED_TOOLS = {
    "create_project",
    "generate_storyboard",
    "get_storyboard",
    "update_scene",
    "approve_storyboard",
    "enqueue_render",
    "get_job_status",
    "list_projects",
    "inspect_quality_report",
    "retry_failed_job",
    "cancel_job",
    "list_assets",
    "system_health",
    "get_capabilities",
}

results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, "PASS" if ok else "FAIL", detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


def payload(result) -> str:
    """Flatten an MCP tool result to text for assertions."""
    parts = []
    for item in result.content:
        text = getattr(item, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


async def main() -> int:
    server = Path(__file__).resolve().parents[1] / "automation" / "mcp_server.py"
    env = dict(os.environ)
    env.setdefault("STUDIO_URL", os.getenv("STUDIO_URL", "http://127.0.0.1:8099"))
    params = StdioServerParameters(command=sys.executable, args=[str(server)], env=env)

    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()

            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            check("tool inventory", EXPECTED_TOOLS <= names, f"{len(names)} tools")
            check("no shell tool exposed", not any("shell" in n or "exec" in n for n in names))

            caps = await session.call_tool("get_capabilities", {})
            check("capabilities call", not caps.isError)
            check("never claims native video", '"native_video": false' in payload(caps))

            health = await session.call_tool("system_health", {})
            check("system_health call", not health.isError)
            check("worker reported alive", '"healthy": true' in payload(health))

            board = await session.call_tool(
                "generate_storyboard",
                {"topic": "MCP integration storyboard", "language": "en", "scenes": 2},
            )
            check("generate_storyboard", not board.isError)
            import json as _json

            board_data = _json.loads(payload(board))
            board_id = board_data["id"]
            check("storyboard is a draft", board_data["status"] == "draft", board_data["status"])

            patched = await session.call_tool(
                "update_scene",
                {"storyboard_id": board_id, "index": 0, "heading": "MCP edited heading"},
            )
            check("update_scene", not patched.isError)
            check("version incremented", _json.loads(payload(patched))["version"] == 2)

            fetched = await session.call_tool("get_storyboard", {"storyboard_id": board_id})
            check("get_storyboard", not fetched.isError)
            check("scene edit persisted", "MCP edited heading" in payload(fetched))

            approved = await session.call_tool(
                "approve_storyboard", {"storyboard_id": board_id}
            )
            check("approve_storyboard", not approved.isError)
            check("status is approved", '"approved"' in payload(approved))

            job = await session.call_tool(
                "create_project",
                {"topic": "MCP render job", "language": "en", "scenes": 2},
            )
            check("create_project", not job.isError)
            job_id = _json.loads(payload(job))["id"]

            # Idempotency must be enforced through the tool surface too.
            again = await session.call_tool(
                "create_project",
                {
                    "topic": "MCP render job",
                    "language": "en",
                    "scenes": 2,
                    "idempotency_key": "mcp-idem-" + job_id[:8],
                },
            )
            dup = await session.call_tool(
                "create_project",
                {
                    "topic": "MCP render job",
                    "language": "en",
                    "scenes": 2,
                    "idempotency_key": "mcp-idem-" + job_id[:8],
                },
            )
            check(
                "idempotency via MCP",
                _json.loads(payload(again))["id"] == _json.loads(payload(dup))["id"],
            )

            deadline = time.time() + 300
            status = ""
            while time.time() < deadline:
                current = await session.call_tool("get_job_status", {"job_id": job_id})
                status = _json.loads(payload(current))["status"]
                if status in {"succeeded", "failed"}:
                    break
                await asyncio.sleep(3)
            check("job rendered via MCP", status == "succeeded", f"status={status}")

            if status == "succeeded":
                qc = await session.call_tool("inspect_quality_report", {"job_id": job_id})
                check("inspect_quality_report", not qc.isError)
                check("QC passed", '"passed": true' in payload(qc))

            listed = await session.call_tool("list_projects", {"limit": 5})
            check("list_projects", not listed.isError)

            assets = await session.call_tool("list_assets", {})
            check("list_assets", not assets.isError)

            bad = await session.call_tool("get_job_status", {"job_id": "not-a-uuid"})
            check("invalid input rejected", bad.isError)

    print("\n| Test | Result | Detail |")
    print("|---|---|---|")
    for name, status_text, detail in results:
        print(f"| {name} | {status_text} | {detail} |")
    failures = [r for r in results if r[1] == "FAIL"]
    print(f"\n{len(results) - len(failures)}/{len(results)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
