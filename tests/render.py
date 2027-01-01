"""Run with python -m tests.render EMPTY_DIRECTORY [--channel msedge]."""
import argparse
import json
import logging
import threading
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageStat
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from tests.sample import populate, generate_reports


def check_report(page, url, name, root):
    errors = []
    files = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def response(res):
        if res.status >= 400:
            errors.append(f'{res.status} {res.url}')
        if res.url.endswith('/export-images') and res.ok:
            files.extend(res.json()['files'])

    page.on("response", response)
    page.goto(url)
    page.wait_for_selector(".report-rendered", timeout=15000)
    page.wait_for_function("""() => {
        const charts = Array.from(document.querySelectorAll('.report-rendered canvas'));
        return charts.length && charts.every(c => {
            const ctx=c.getContext('2d');
            return c.width && c.height && ctx.getImageData(0,0,c.width,c.height).data.some(x=>x);
        });
    }""")
    page.evaluate("document.fonts.ready")
    page.screenshot(path=root / (name + ".png"))
    for size in (680, 860, 1280, 860, 1280):
        page.set_viewport_size({"width": size, "height": 880})
        page.wait_for_timeout(350)
        width = page.evaluate("document.documentElement.scrollWidth")
        if width > size + 1:
            print(page.evaluate("""() => [...document.querySelectorAll('body *')].filter(x=>x.getBoundingClientRect().right>innerWidth+2).slice(0,12).map(x=>[x.tagName, x.id, x.className, x.clientWidth])"""))
        assert width <= size + 1, (name, width, size)
    page.locator('#rv-theme-btn').click()
    assert page.locator('html').get_attribute('data-bs-theme') == 'dark'
    page.locator('#rv-theme-btn').click()
    page.locator('.report-scope-info summary').click()
    assert page.locator('.global-scope-banner').is_visible()
    page.locator('.report-scope-info summary').click()
    text = page.locator('.report-rendered').inner_text()
    assert 'undefined' not in text and 'NaN' not in text and len(text) > 180
    pdf = page.pdf(path=root / (name + '.pdf'), print_background=True, format="A4")
    page.emulate_media(media="print")
    assert not page.locator(".report-rendered button:visible:not(.calendar-cell)").count()
    assert not page.locator(".screen-hint:visible, .calendar-hint:visible").count()
    page.emulate_media(media="screen")
    assert pdf.startswith(b'%PDF') and len(pdf) > 20000
    page.locator("#exportImagesBtn").click()
    page.locator('#iePrivacy').select_option('mask')
    group = name in ("group", "merged")
    if name == 'merged':
        page.locator('#ieLongPosterJpg').uncheck()
    page.locator('#ieGroupPagesBtn' if group else '#ieExportLocalBtn').click(timeout=30000)
    page.wait_for_function("() => /已保存|已生成|失败/.test(document.querySelector('#ieStatus').innerText)", timeout=120000)
    status = page.locator('#ieStatus').inner_text()
    print(name, status, len(files), errors, flush=True)
    assert '失败' not in status and not errors
    assert len(files) == len(set(files)) and (len(files) == 5 if group else len(files) == 9)
    for path in files:
        assert root / "images" in Path(path).parents
        with Image.open(path) as im:
            im.load()
            assert im.width >= 720 and im.height >= 720
            assert im.format == ('PNG' if path.endswith('.png') else 'JPEG')
            assert max(ImageStat.Stat(im).stddev[:3]) > 8, path
    return files


def check_config(browser, url, root):
    from core.config import config
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    with patch.object(config, "config_file", root / "temp-config.json"), patch.object(config, "config", config.config):
        page.goto(url + "/config")
        token = page.locator("#qce-token-input")
        token.fill("synthetic-test-token")
        button = page.locator('[data-action="save-paths"]')
        button.click()
        page.wait_for_function("() => document.querySelector('#qce-token-input').value === ''")
        assert config.get("paths.qce_token") == "synthetic-test-token"
        page.reload()
        assert "synthetic-test-token" not in page.content()
        page.locator("#qce-token-clear").check()
        button.click()
        page.wait_for_function("() => !document.querySelector('#qce-token-clear').checked")
        assert not config.get("paths.qce_token")
    assert not errors, errors
    page.close()


def check_center(browser, url):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + '/report-center')
    page.wait_for_function("() => document.querySelector('#endDate').value === '2025-12-31'")
    page.wait_for_selector('.history-report-item')
    assert page.locator('.history-report-item').count() == 4
    page.locator('#reportType').select_option('duo')
    page.wait_for_function("() => document.querySelector('#duoContactSelect').options.length === 3")
    assert page.locator('#rankingWrap').is_hidden()
    page.locator('#reportType').select_option('group')
    page.wait_for_function("() => document.querySelector('#groupSelect').options.length === 2")
    assert page.locator('#aiSwitchWrap').is_hidden()
    page.locator('#groupSelect').select_option(index=[0, 1])
    assert '2' in page.locator('#groupSelectCount').inner_text()
    page.locator('#clearGroupBtn').click()
    assert '0' in page.locator('#groupSelectCount').inner_text()
    assert not errors, errors
    page.close()


def main(root, channel):
    root.mkdir(parents=True, exist_ok=False)
    app = populate(root)
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with patch("analyzers.group_report_generator._prewarm_avatars_async"), \
         patch("processors.avatar_service._download_image", return_value=None), \
         patch("processors.avatar_service._download_image_bounded", return_value=None), \
         make_server("127.0.0.1", 0, app, threaded=True) as server:
        reports = generate_reports(app.test_client())
        (root / 'ids.json').write_text(json.dumps(reports), encoding='utf8')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=channel, headless=True)
                check_config(browser, f"http://127.0.0.1:{server.server_port}", root)
                check_center(browser, f"http://127.0.0.1:{server.server_port}")
                results = {}
                for name, rid in reports.items():
                    page = browser.new_page(viewport={"width": 1280, "height": 880})
                    try:
                        results[name] = check_report(page, f"http://127.0.0.1:{server.server_port}/report-view/{rid}", name, root)
                    except Exception:
                        page.screenshot(path=root / f'error-{name}.png')
                        print(page.locator("body").inner_text()[:500])
                        raise
                    finally:
                        page.close()
                browser.close()
                (root / "files.json").write_text(json.dumps(results, ensure_ascii=False), encoding='utf8')
        finally:
            server.shutdown()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("directory", type=Path)
    args.add_argument("--channel", default=None)
    options = args.parse_args()
    main(options.directory.resolve(), options.channel)
