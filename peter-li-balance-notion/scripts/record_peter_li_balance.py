#!/usr/bin/env python3
"""Append a Peter Li balance ledger row to Notion via the Notion MCP server."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, ROUND_HALF_UP


DEFAULT_DATA_SOURCE_ID = "beeecc3f-108a-4bd1-be6f-e492252734d8"
DEFAULT_MCP_URL = "https://mcp.notion.com/mcp"
DEFAULT_TOKEN_URL = "https://mcp.notion.com/token"
DEFAULT_CLIENT_ID = "8axZUCSxI9PUMnt8"
KEYCHAIN_SERVICE = "Codex MCP Credentials"
KEYCHAIN_ACCOUNT = "notion|eac663db915250e7"


def money(value: str | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def run_capture(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True)


def load_keychain_credential() -> dict:
    raw = run_capture(
        [
            "security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ]
    )
    credential = json.loads(raw)
    token_response = credential["token_response"]
    if isinstance(token_response, str):
        token_response = json.loads(token_response)
    credential["token_response"] = token_response
    return credential


def save_keychain_credential(credential: dict) -> None:
    payload = json.dumps(credential, ensure_ascii=False, separators=(",", ":"))
    subprocess.check_call(
        [
            "security",
            "add-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            payload,
            "-U",
        ],
        stdout=subprocess.DEVNULL,
    )


def curl_json(args: list[str]) -> dict | None:
    headers_file = tempfile.NamedTemporaryFile(delete=False).name
    body_file = tempfile.NamedTemporaryFile(delete=False).name
    try:
        rc = subprocess.call(["curl", "-sS", "-D", headers_file, "-o", body_file] + args)
        headers = open(headers_file, encoding="utf-8", errors="ignore").read()
        body = open(body_file, encoding="utf-8", errors="ignore").read()
    finally:
        for path in (headers_file, body_file):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    statuses = [int(m.group(1)) for m in re.finditer(r"HTTP/\S+\s+(\d+)", headers)]
    if rc or (statuses and statuses[-1] >= 400):
        status = statuses[-1] if statuses else "?"
        raise RuntimeError(f"curl failed rc={rc} status={status} body={body[:700]}")
    return json.loads(body) if body.strip() else None


def refresh_if_needed(credential: dict) -> dict:
    if credential.get("expires_at", 0) > int(time.time() * 1000) + 120_000:
        return credential

    refresh_token = credential["token_response"].get("refresh_token")
    if not refresh_token:
        return credential

    new_token = curl_json(
        [
            DEFAULT_TOKEN_URL,
            "-H",
            "Accept: application/json",
            "-H",
            "Content-Type: application/x-www-form-urlencoded",
            "--data-urlencode",
            "grant_type=refresh_token",
            "--data-urlencode",
            f"refresh_token={refresh_token}",
            "--data-urlencode",
            f"client_id={credential.get('client_id', DEFAULT_CLIENT_ID)}",
        ]
    )
    if not new_token:
        return credential
    if "refresh_token" not in new_token:
        new_token["refresh_token"] = refresh_token

    credential["token_response"] = new_token
    credential["expires_at"] = int(time.time() * 1000) + int(new_token.get("expires_in", 3600)) * 1000
    save_keychain_credential(credential)
    return credential


def parse_mcp_response(body: str) -> dict | None:
    data_chunks = []
    for event in body.split("\n\n"):
        lines = [line[5:].lstrip() for line in event.splitlines() if line.startswith("data:")]
        if lines:
            data_chunks.append("\n".join(lines))
    if data_chunks:
        return json.loads(data_chunks[-1])
    return json.loads(body) if body.strip() else None


class McpClient:
    def __init__(self, url: str, access_token: str) -> None:
        self.url = url
        self.access_token = access_token
        self.next_id = 1
        self.session_id: str | None = None

    def call(self, method: str, params: dict | None = None, notify: bool = False) -> dict | None:
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notify:
            payload["id"] = self.next_id
            self.next_id += 1

        headers_file = tempfile.NamedTemporaryFile(delete=False).name
        body_file = tempfile.NamedTemporaryFile(delete=False).name
        cmd = [
            "curl",
            "-sS",
            "-D",
            headers_file,
            "-o",
            body_file,
            self.url,
            "-H",
            f"Authorization: Bearer {self.access_token}",
            "-H",
            "Content-Type: application/json",
            "-H",
            "Accept: application/json, text/event-stream",
            "-H",
            "MCP-Protocol-Version: 2025-03-26",
        ]
        if self.session_id:
            cmd += ["-H", f"Mcp-Session-Id: {self.session_id}"]
        cmd += ["--data-binary", json.dumps(payload, ensure_ascii=False)]

        try:
            rc = subprocess.call(cmd)
            headers = open(headers_file, encoding="utf-8", errors="ignore").read()
            body = open(body_file, encoding="utf-8", errors="ignore").read()
        finally:
            for path in (headers_file, body_file):
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass

        statuses = [int(m.group(1)) for m in re.finditer(r"HTTP/\S+\s+(\d+)", headers)]
        if rc or (statuses and statuses[-1] >= 400):
            status = statuses[-1] if statuses else "?"
            raise RuntimeError(f"MCP call failed rc={rc} status={status} body={body[:700]}")

        for line in headers.splitlines():
            if line.lower().startswith("mcp-session-id:"):
                self.session_id = line.split(":", 1)[1].strip()

        result = parse_mcp_response(body)
        if result and result.get("error"):
            raise RuntimeError(json.dumps(result["error"], ensure_ascii=False))
        return result

    def initialize(self) -> None:
        self.call(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "peter-li-balance-notion", "version": "0.1"},
            },
        )
        try:
            self.call("notifications/initialized", {}, notify=True)
        except Exception:
            pass


def load_auth() -> tuple[str, str]:
    env_token = os.environ.get("NOTION_MCP_ACCESS_TOKEN")
    if env_token:
        return DEFAULT_MCP_URL, env_token

    credential = refresh_if_needed(load_keychain_credential())
    return credential.get("url", DEFAULT_MCP_URL), credential["token_response"]["access_token"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a Peter Li balance change in Notion.")
    parser.add_argument("--date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--before", required=True, help="Previous balance")
    parser.add_argument("--amount", required=True, help="Signed amount: negative for fee, positive for recharge")
    parser.add_argument("--remark", required=True, help="Notion title/remark")
    parser.add_argument("--data-source-id", default=os.environ.get("PETER_LI_NOTION_DATA_SOURCE_ID", DEFAULT_DATA_SOURCE_ID))
    args = parser.parse_args()

    before = money(args.before)
    amount = money(args.amount)
    after = money(before + amount)

    url, access_token = load_auth()
    client = McpClient(url, access_token)
    client.initialize()

    properties = {
        "备注": args.remark,
        "date:日期:start": args.date,
        "date:日期:is_datetime": 0,
        "变更前余额": float(before),
        "费用金额": float(amount),
        "变更后余额": float(after),
    }
    result = client.call(
        "tools/call",
        {
            "name": "notion-create-pages",
            "arguments": {
                "parent": {"data_source_id": args.data_source_id},
                "pages": [{"properties": properties}],
            },
        },
    )

    content = result.get("result", {}).get("content", []) if result else []
    text = "\n".join(item.get("text", "") for item in content if item.get("type") == "text")
    print(json.dumps({"before": str(before), "amount": str(amount), "after": str(after), "notion": text}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
