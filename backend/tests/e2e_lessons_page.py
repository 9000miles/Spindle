"""经验审核页真实浏览器测试用例。

不走 pytest：需要已启动的后端(8765)+前端(5173)和本机 Chrome，通过 CDP 驱动真实页面。
运行：python backend/tests/e2e_lessons_page.py
验证点：页面渲染候选 → 选「丢弃」填理由 → 确认审核 → 页面显示审核结果，无 JS 异常。
"""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[2]
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
CDP_PORT = 9224
PROFILE = ROOT / ".e2e-lessons-profile"
SCREENSHOT = ROOT / ".e2e-lessons.png"
BASE = "http://127.0.0.1:5173"
PROJECT = "demo-app"
PAGE_URL = f"{BASE}/projects/{PROJECT}/lessons"
DB = ROOT / "workspace" / "state.db"

sys.path.insert(0, str(ROOT / "backend"))
from app.storage.lessons import LessonStore  # noqa: E402


def seed() -> list[str]:
    """准备两条待审候选；重复运行时重置为未审，使用例可反复执行。"""
    import sqlite3

    store = LessonStore(DB)
    items = store.list_candidates(project_id=PROJECT)
    if items:
        conn = sqlite3.connect(DB)
        conn.execute(
            "UPDATE lesson_candidates SET status='proposed', role_id='dev' WHERE project_id=?",
            (PROJECT,),
        )
        conn.execute(
            "DELETE FROM lesson_decisions WHERE candidate_id IN "
            "(SELECT id FROM lesson_candidates WHERE project_id=?)",
            (PROJECT,),
        )
        conn.commit()
        conn.close()
        return [item["id"] for item in items]

    ids = []
    for content, target in [
        ("真实页面测试：先写验收标准再动手编码，返工明显减少", "role_memory"),
        ("真实页面测试：这次需求临时取消，经验不适用", "discard"),
    ]:
        item = store.add_candidate(
            project_id=PROJECT,
            task_id="task_3218cce0d68f",
            run_id="run_e2e_lessons",
            role_id="dev",
            content=content,
            suggested_target=target,
        )
        ids.append(item.id)
    return ids


async def main() -> int:
    ids = seed()
    print("SEED", ids, flush=True)
    proc = subprocess.Popen(
        [
            str(CHROME), "--headless=new", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={PROFILE}", "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        targets: list[dict] | None = None
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{CDP_PORT}/json", timeout=1
                ) as resp:
                    targets = json.load(resp)
                if any(t["type"] == "page" for t in targets):
                    break
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.5)
        if not targets:
            print("FAIL CDP 未就绪")
            return 1

        page = next(t for t in targets if t["type"] == "page")
        async with websockets.connect(
            page["webSocketDebuggerUrl"], max_size=10_000_000
        ) as ws:
            seq = 0
            events: list[dict] = []

            async def call(method: str, params: dict | None = None) -> dict:
                nonlocal seq
                seq += 1
                current = seq
                await ws.send(
                    json.dumps({"id": current, "method": method, "params": params or {}})
                )
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == current:
                        return msg
                    events.append(msg)

            async def evaluate(expr: str) -> object:
                result = await call(
                    "Runtime.evaluate",
                    {
                        "expression": expr,
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                )
                return result.get("result", {}).get("result", {}).get("value")

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": PAGE_URL})
            await asyncio.sleep(3)

            body = await evaluate("document.body.innerText") or ""
            print("PAGE_TEXT", body[:600], flush=True)

            # 断言 1：页面渲染出测试候选和审核控件
            assert "项目 · 经验" in body, "页面标题没出现「项目 · 经验」"
            assert "真实页面测试" in body, "候选内容没渲染"
            assert "确认审核" in body, "审核按钮没渲染"

            # 交互：选「丢弃」、填理由、点确认（无需模型，结果稳定可断言）
            filled = await evaluate(
                """
                (() => {
                  const row = document.querySelector('li.task-row');
                  if (!row) return 'NO_ROW';
                  const sel = row.querySelector('select');
                  const selSetter = Object.getOwnPropertyDescriptor(
                    window.HTMLSelectElement.prototype, 'value').set;
                  selSetter.call(sel, 'discard');
                  sel.dispatchEvent(new Event('change', { bubbles: true }));
                  const ta = row.querySelector('textarea');
                  const taSetter = Object.getOwnPropertyDescriptor(
                    window.HTMLTextAreaElement.prototype, 'value').set;
                  taSetter.call(ta, '真实页面测试：这条经验不适用');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                  return sel.value + '|' + ta.value;
                })()
                """
            )
            print("FILL", filled, flush=True)
            await asyncio.sleep(0.3)
            clicked = await evaluate(
                """
                (() => {
                  const btn = [...document.querySelectorAll('button')]
                    .find(b => b.textContent.includes('确认审核'));
                  if (!btn) return 'NO_BUTTON';
                  btn.click();
                  return 'OK';
                })()
                """
            )
            print("CLICK", clicked, flush=True)

            body2 = ""
            for _ in range(40):
                await asyncio.sleep(0.5)
                body2 = await evaluate("document.body.innerText") or ""
                if "审核结果" in body2:
                    break
            print("AFTER", body2[:800], flush=True)

            # 断言 2：审核后页面显示真实后端写回的结果
            assert "审核结果" in body2, "审核后没显示审核结果"
            assert "真实页面测试：这条经验不适用" in body2, "审核理由没显示"
            assert "已丢弃" in body2, "状态没变成已丢弃"

            shot = await call("Page.captureScreenshot", {"format": "png"})
            if "result" in shot and "data" in shot["result"]:
                SCREENSHOT.write_bytes(base64.b64decode(shot["result"]["data"]))
                print("SCREENSHOT", SCREENSHOT, flush=True)

            errors = [
                e for e in events if e.get("method") == "Runtime.exceptionThrown"
            ]
            assert not errors, f"页面有 {len(errors)} 个 JS 异常"
            print("PASS", flush=True)
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
