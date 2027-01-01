"""Optional headless export. Run the same Chart.js and canvas code as the desktop."""
import os
import threading

from desktop_server import make_bridge


def render_installed(exe, args):
    """Use the same fixed WebView2 and WPF renderer as the installed client."""
    import json
    import subprocess
    import tempfile
    from pathlib import Path
    if args.pdf and args.privacy:
        raise ValueError("--privacy 仅适用于图片。PDF 包含原始报告内容。")
    with tempfile.TemporaryDirectory(prefix="chat-insight-") as tmp:
        result = Path(tmp) / "result.json"
        command = [str(exe), "--render", str(args.id), "--result", str(result)]
        if args.db:
            command += ["--db", str(args.db)]
        if args.pdf:
            command += ["--pdf", str(args.pdf)]
        else:
            command += ["--images", str(args.images), "--privacy", args.privacy or "mask"]
        proc = subprocess.run(command, timeout=600)
        if not result.exists():
            raise RuntimeError(f"桌面渲染器未返回结果，退出码 {proc.returncode}")
        data = json.loads(result.read_text(encoding="utf-8"))
        if proc.returncode or "error" in data:
            raise RuntimeError(data.get("error", "渲染失败"))
        return data


def render(app, args):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("请先安装 requirements-render.txt 中的 Playwright") from exc

    from core.config import config
    from reports.storage import get_global_report_storage
    report_id = str(args.id)
    report = get_global_report_storage().get_report(report_id)
    if report is None:
        raise ValueError("报告不存在")
    if args.images:
        config.config.setdefault("export", {})["images"] = str(args.images.resolve())
    if args.pdf and args.privacy:
        raise ValueError("--privacy 仅适用于图片。PDF 包含原始报告内容。")
    server, info = make_bridge(app)
    with server, sync_playwright() as pw:
        channel = args.channel or ("msedge" if os.name == "nt" else "chromium")
        browser = pw.chromium.launch(channel=channel if channel != "chromium" else None, headless=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})

            def authorize(route):
                if route.request.url.startswith(info["url"]):
                    route.continue_(headers={**route.request.headers, "X-Chat-Session": info["token"]})
                else:
                    route.abort()

            page.route("**/*", authorize)
            page.goto(info["url"] + "report-view/" + report_id)
            page.wait_for_selector(".report-rendered")
            page.evaluate("document.fonts.ready")
            page.evaluate("""() => {
                for (const chart of Object.values(Chart.instances)) chart.update('none');
            }""")
            if args.pdf:
                pdf = page.pdf(format="A4", print_background=True)
                with args.pdf.open("xb") as out:
                    out.write(pdf)
                return {"report_id": report_id, "file": str(args.pdf.resolve())}

            files = []

            def saved(response):
                if response.ok and response.url.endswith("/export-images"):
                    files.extend(response.json()["files"])

            page.on("response", saved)
            page.locator("#exportImagesBtn").click()
            page.locator("#iePrivacy").select_option(args.privacy or "mask")
            is_group = report["report_type"] == "group"
            page.locator("#ieGroupPagesBtn" if is_group else "#ieExportLocalBtn").click()
            page.wait_for_function("() => /已保存|已生成|失败/.test(document.querySelector('#ieStatus').innerText)",
                                   timeout=180000)
            status = page.locator("#ieStatus").inner_text()
            if "失败" in status or not files:
                raise RuntimeError(status)
            return {"report_id": report_id, "files": files, "count": len(files)}
        finally:
            browser.close()
            server.shutdown()
            worker.join()
