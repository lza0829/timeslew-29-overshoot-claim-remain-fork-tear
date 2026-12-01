"""验收脚本共享工具：每个用例用全新临时库，经 ASGI 打真实 HTTP 语义。

用 `python -I` 运行；脚本目录与被测数据目录隔离，不 import 任何外部数据目录里的模块。
httpx 的 ASGITransport 仅支持异步，故本工具与用例都走 asyncio。
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

# 模块加载即钉好 backend 路径，保证后续 from app... 可用
BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402


class ApiHarness:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="timeslew-test-")
        self.db_path = Path(self.tmp.name) / "test.db"
        os.environ["TIMESLEW_DB"] = str(self.db_path)
        os.environ.pop("TIMESLEW_SLEW_FAIL_AFTER_WRITE", None)
        from app.main import app  # noqa: E402
        from app.seed import seed_if_empty  # noqa: E402
        self.app = app
        seed_if_empty()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        )

    async def close(self):
        await self.client.aclose()
        self.tmp.cleanup()
        os.environ.pop("TIMESLEW_SLEW_FAIL_AFTER_WRITE", None)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    # ---- 便捷封装 ----
    async def call(self, method: str, path: str, json=None):
        return await self.client.request(method, f"/api{path}", json=json)

    async def open_ticket(self, device_id=1, source_id=1, mode="缓变"):
        r = await self.call("POST", "/校时单", {"device_id": device_id, "source_id": source_id, "mode": mode})
        assert r.status_code == 200, r.text
        return r.json()

    async def slew(self, ticket_id: int, apply_ms: int):
        return await self.call("POST", f"/拧表/{ticket_id}", {"apply_ms": apply_ms})

    async def close_ticket(self, ticket_id: int):
        return await self.call("POST", f"/校时单/{ticket_id}/收口")

    async def rollback_ticket(self, ticket_id: int):
        return await self.call("POST", f"/校时单/{ticket_id}/失败回滚")

    async def step(self, ticket_id: int):
        return await self.call("POST", f"/拨表/{ticket_id}")

    async def device(self, device_id=1):
        return (await self.call("GET", f"/设备/{device_id}")).json()

    async def align(self):
        return (await self.call("GET", "/对读")).json()

    async def audit(self, ticket_id: int | None = None):
        path = "/超拧审计" if ticket_id is None else f"/超拧审计/{ticket_id}"
        r = await self.call("GET", path)
        assert r.status_code == 200, r.text
        return r.json()

    async def set_local(self, device_id: int, local_ms: int):
        r = await self.call("PATCH", f"/设备/{device_id}", {"local_ms": local_ms})
        assert r.status_code == 200, r.text
        return r.json()

    def fail_next_slew(self):
        os.environ["TIMESLEW_SLEW_FAIL_AFTER_WRITE"] = "1"

    def unfault(self):
        os.environ.pop("TIMESLEW_SLEW_FAIL_AFTER_WRITE", None)


PASS = "PASS"
FAIL = "FAIL"


class Checker:
    def __init__(self, title: str):
        self.title = title
        self.failures = []
        self.logs = []

    def ok(self, cond: bool, msg: str):
        mark = PASS if cond else FAIL
        self.logs.append(f"  [{mark}] {msg}")
        if not cond:
            self.failures.append(msg)

    def eq(self, actual, expected, label: str):
        self.ok(actual == expected, f"{label}: 期望={expected} 实际={actual}")

    def report(self) -> bool:
        print(f"\n=== {self.title} ===")
        for line in self.logs:
            print(line)
        if self.failures:
            print(f"  结果: 失败 {len(self.failures)} 项")
            return False
        print("  结果: 全部通过")
        return True


def run(coro):
    return asyncio.run(coro)
