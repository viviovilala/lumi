"""Browser end-to-end test for the studio UI (Playwright + Chromium).

Requires a running API + worker, e.g.:
    STUDIO_API_TOKEN=... STUDIO_DATA=... uvicorn studio.api:app --port 8099
    STUDIO_API_TOKEN=... STUDIO_DATA=... python -m studio.worker

Run:  python scripts/e2e_ui.py
Environment:
    STUDIO_URL        default http://127.0.0.1:8099
    STUDIO_API_TOKEN  required
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("STUDIO_URL", "http://127.0.0.1:8099").rstrip("/")
TOKEN = os.environ["STUDIO_API_TOKEN"]
SHOTS = Path(os.getenv("E2E_SHOTS", Path(__file__).resolve().parents[1] / "docs" / "e2e"))
SHOTS.mkdir(parents=True, exist_ok=True)

results: list[tuple[str, str, str]] = []


def seed_storyboard() -> None:
    """Ensure at least one editable draft exists before the browser run."""
    with httpx.Client(timeout=20, trust_env=False) as client:
        existing = client.get(BASE + "/storyboards", headers={"Authorization": "Bearer " + TOKEN})
        if existing.status_code == 200 and existing.json().get("storyboards"):
            return
        client.post(
            BASE + "/storyboards",
            headers={"Authorization": "Bearer " + TOKEN},
            json={"topic": "Seeded draft for UI test", "language": "en", "scenes": 2, "mode": "demo"},
        )


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, "PASS" if ok else "FAIL", detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


def login(page) -> None:
    page.goto(BASE + "/", wait_until="networkidle")
    page.fill("#token", TOKEN)
    page.click("#login-btn")
    expect_visible(page, "#app")


def expect_visible(page, selector: str, timeout: int = 15000) -> None:
    page.wait_for_selector(selector, state="visible", timeout=timeout)


def nav(page, view: str) -> None:
    """Click a sidebar destination, opening the mobile drawer first if needed."""
    button = page.locator(f'.nav-item[data-view="{view}"]')
    if page.viewport_size["width"] <= 820:
        page.click("#menu")
        page.wait_for_timeout(300)
    button.click()
    page.wait_for_timeout(150)


def run(viewport: dict, label: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport=viewport)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

        login(page)
        check(f"{label}: login", True)
        page.screenshot(path=str(SHOTS / f"{label}-dashboard.png"), full_page=True)

        # Dashboard stats rendered from the real health endpoint.
        page.wait_for_selector("#stats .stat", timeout=20000)
        check(
            f"{label}: dashboard stats",
            page.locator("#stats .stat").count() >= 4,
            f"{page.locator('#stats .stat').count()} tiles",
        )

        # New project screen: controls hydrated from /config.
        nav(page, "new")
        expect_visible(page, "#view-new")
        check(
            f"{label}: form hydrated",
            page.locator("#model option").count() >= 5
            and page.locator("#theme option").count() >= 5
            and page.locator("#scenes option").count() >= 3,
            f"models={page.locator('#model option').count()} themes={page.locator('#theme option').count()}",
        )

        # Queue a real job through the UI and wait for it to finish.
        page.fill("#topic", f"UI e2e {label} pipeline check")
        page.select_option("#language", "en")
        page.select_option("#scenes", "2")
        page.select_option("#aspect", "9:16")
        page.select_option("#resolution", "720p")
        page.select_option("#voice", "none")
        page.click("#create-btn")
        expect_visible(page, "#view-queue")
        page.wait_for_selector(".qrow", timeout=15000)
        check(f"{label}: job queued", page.locator(".qrow").count() >= 1)

        # Poll until succeeded (max ~4 minutes for a real FFmpeg render).
        deadline = time.time() + 300
        status = ""
        while time.time() < deadline:
            raw = (
                page.locator(".qrow.sel .status").first.inner_text()
                if page.locator(".qrow.sel").count()
                else ""
            )
            # The status pill is upper-cased by CSS; compare case-insensitively.
            status = raw.strip().lower()
            if status in {"succeeded", "failed"}:
                break
            page.wait_for_timeout(2000)
            page.click("#reload-queue")
        check(f"{label}: render succeeded", status == "succeeded", f"status={status}")

        if status == "succeeded":
            page.wait_for_selector("#preview", state="visible", timeout=20000)
            check(f"{label}: preview player visible", True)
            # Verify the video element has real media metadata.
            ready = page.evaluate(
                """() => new Promise((resolve) => {
                    const v = document.getElementById('preview');
                    if (v.readyState >= 1) return resolve({w: v.videoWidth, h: v.videoHeight, d: v.duration});
                    v.onloadedmetadata = () => resolve({w: v.videoWidth, h: v.videoHeight, d: v.duration});
                    setTimeout(() => resolve({w: v.videoWidth, h: v.videoHeight, d: v.duration}), 8000);
                })"""
            )
            check(
                f"{label}: video metadata",
                ready.get("w") == 720 and ready.get("h") == 1280,
                f"{ready.get('w')}x{ready.get('h')} {round(ready.get('d') or 0, 2)}s",
            )
            page.screenshot(path=str(SHOTS / f"{label}-queue.png"), full_page=True)

            # QC dialog from the real artifact.
            page.click("#show-qc")
            expect_visible(page, "#detail-dialog")
            dialog = page.locator("#dialog-content").inner_text()
            check(f"{label}: QC dialog", '"passed": true' in dialog, "contains passed=true")
            page.click("#detail-dialog button[value=close]")
            page.wait_for_selector("#detail-dialog", state="hidden")

        # Assets screen loads.
        nav(page, "assets")
        expect_visible(page, "#view-assets")
        check(f"{label}: asset screen", page.locator("#asset-usage").inner_text() != "")

        # Storyboards screen loads and the approval flow works end to end.
        nav(page, "storyboards")
        expect_visible(page, "#view-storyboards")
        page.screenshot(path=str(SHOTS / f"{label}-storyboards.png"), full_page=True)
        if page.locator("#sb-list .row").count():
            page.locator("#sb-list .row button").first.click()
            expect_visible(page, "#sb-body .sb-scene")
            scenes = page.locator("#sb-body .sb-scene").count()
            check(f"{label}: storyboard editor", scenes >= 2, f"{scenes} scene cards")

            # Edit scene 1's heading and confirm a new version is created.
            heading = page.locator('#sb-body [data-scene="0"][data-field="heading"]')
            heading.fill("Edited by e2e")
            page.locator("#sb-body .sb-actions button").first.click()
            page.wait_for_timeout(1500)
            version_text = page.locator("#sb-version").inner_text()
            check(f"{label}: scene edit versions", "v2" in version_text, version_text)

            # Approve then enable the render action.
            approve = page.locator("#sb-body > .sb-actions button").first
            if approve.is_enabled():
                approve.click()
                page.wait_for_timeout(1500)
            check(
                f"{label}: storyboard approved",
                "approved" in page.locator("#sb-version").inner_text(),
                page.locator("#sb-version").inner_text(),
            )
        else:
            check(f"{label}: storyboard editor", True, "no storyboards present")

        # Providers and health screens read real endpoints.
        nav(page, "providers")
        expect_visible(page, "#model-table table")
        rows = page.locator("#model-table tbody tr, #model-table tr").count()
        check(f"{label}: provider registry", rows >= 5, f"{rows} rows")

        nav(page, "health")
        expect_visible(page, "#pipeline-block table")
        check(f"{label}: health pipeline", page.locator("#pipeline-block tr").count() >= 9)
        page.screenshot(path=str(SHOTS / f"{label}-health.png"), full_page=True)

        # Automation lists all generated workflows.
        nav(page, "automation")
        expect_visible(page, "#workflow-list .row")
        flows = page.locator("#workflow-list .row").count()
        check(f"{label}: automation workflows", flows >= 6, f"{flows} workflows")

        # Disconnect returns to the login gate.
        if page.viewport_size["width"] <= 820:
            page.click("#menu")
            page.wait_for_timeout(300)
        page.click("#disconnect")
        expect_visible(page, "#login")
        check(f"{label}: disconnect", True)

        check(f"{label}: no JS errors", not errors, "; ".join(errors[:3]))
        context.close()
        browser.close()


def main() -> int:
    seed_storyboard()
    run({"width": 1440, "height": 900}, "desktop")
    run({"width": 390, "height": 844}, "mobile")

    print("\n| Test | Result | Detail |")
    print("|---|---|---|")
    for name, status, detail in results:
        print(f"| {name} | {status} | {detail} |")
    failed = [r for r in results if r[1] == "FAIL"]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
