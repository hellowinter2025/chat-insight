import base64
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from cli import request, wait_task, parser, run
from core.cache import QueryCache
from tests.sample import populate, generate_reports


class CacheTests(unittest.TestCase):
    def test_lru_and_ttl(self):
        now = [0]
        cache = QueryCache(2, lambda: now[0])
        cache.get("a", 5, lambda: 10)
        cache.get("b", 5, lambda: 20)
        self.assertEqual(cache.get("a", 5, lambda: 0), 10)
        cache.get("c", 5, lambda: 30)
        self.assertEqual(cache.get("b", 5, lambda: 21), 21)
        now[0] = 5
        self.assertEqual(cache.get("c", 5, lambda: 31), 31)

    def test_clear_during_load(self):
        cache = QueryCache()
        def producer():
            cache.clear()
            return "stale"
        cache.get("a", 30, producer)
        self.assertEqual(cache.get("a", 30, lambda: "new"), "new")


class Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.db = cls.root / "sample.db"
        cls.app = populate(cls.root)
        cls.client = cls.app.test_client()
        from web.app import _response_cache
        from processors.avatar_service import _dir_cache
        from analyzers.duo_report_generator import _SELF_SENDER_CACHE
        for cache in [_response_cache, _dir_cache, _SELF_SENDER_CACHE]:
            cls.addClassCleanup(cache.close)
        with patch("analyzers.group_report_generator._prewarm_avatars_async"):
            cls.ids = generate_reports(cls.client)

    def report(self, kind):
        return request(self.client, "reports/" + self.ids[kind])

    def command(self, *args):
        return run(self.client, parser().parse_args(list(args)))

    def test_settings_isolate_db_override_and_token(self):
        from core.config import config
        target = self.root / "temp-config.json"
        secret = "test-only-qce-token"
        with patch.object(config, 'config_file', target), patch.object(config, "config", config.config):
            original = config.config["database"]["path"]
            result = request(self.client, "config/paths", {"qce_token": secret})
            self.assertTrue(result['paths']['has_qce_token'])
            self.assertNotIn(secret, str(result))
            request(self.client, "config/paths", {"qce_port": 40700})
            stored = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(stored["database"]["path"], original)
            self.assertNotEqual(stored["database"]["path"], str(self.db))
            self.assertEqual(config.get("database.path"), str(self.db))
            self.assertEqual(stored["paths"]["qce_token"], secret)
            for path in ["/config", "/", "/report-view/" + self.ids["duo"]]:
                self.assertNotIn(secret.encode(), self.client.get(path).data)
            request(self.client, "config/paths", {"qce_token": ""})
            self.assertEqual(config.get("paths.qce_token"), "")

    def test_failed_settings_write(self):
        from core.config import config
        target = self.root / "readonly.json"
        target.write_text("{}", encoding="utf8")
        value = config.get('paths.qq_data')
        with patch.object(config, "config_file", target), patch("core.config.os.replace", side_effect=PermissionError):
            url = "/api/config/paths"
            self.assertEqual(self.client.post(url, json={"qce_port": -1}).status_code, 400)
            response = self.client.post(url, json={"qq_data": "unable-to-save"})
            self.assertEqual(response.status_code, 500)
            self.assertEqual(config.get('paths.qq_data'), value)
            self.assertEqual(target.read_text(encoding="utf8"), "{}")
            self.assertFalse(list(self.root.glob("*.tmp")))

    def test_web_pages(self):
        for path in ['/', '/import', '/config', '/export', '/analytics', '/annual', '/report-center',
                     '/logs', '/database', '/report-view/' + self.ids['duo']]:
            with self.subTest(path=path):
                self.assertIn(self.client.get(path).status_code, (200, 302))

    def test_statistics(self):
        stats = self.command("stats")
        self.assertEqual([stats[k] for k in ('total_messages', 'total_users', 'active_days')], [292, 4, 97])
        for name in ('hourly-pattern', 'weekly-pattern', 'ranking'):
            self.assertEqual(sum(x['message_count'] for x in request(self.client, 'stats/' + name)), 292)
        self.assertEqual(request(self.client, "stats/annual", year=2025)["total_messages"], 292)
        for name in ('keywords', 'type-distribution', 'platform-distribution'):
            self.assertTrue(request(self.client, 'stats/' + name))

    def test_personal_direction_and_inclusive_end(self):
        basic = self.report("personal")["basic_stats"]
        self.assertEqual(basic["last_message_at"], "2025-12-31 23:59:59")
        self.assertEqual(basic["sent_messages"], 82)
        self.assertEqual(basic["received_messages"], 210)
        self.assertEqual(basic["private_received_messages"], 50)
        self.assertEqual(basic["group_sent_messages"], 32)

    def test_duo(self):
        basic = self.report("duo")["basic_stats"]
        self.assertEqual(basic["total_messages"], 96)
        self.assertEqual(basic["user1_stats"]["message_count"], 48)
        self.assertEqual(basic["user2_stats"]["message_count"], 48)

    def test_groups(self):
        merged = self.report("merged")
        self.assertEqual(self.report("group")["basic_stats"]["total_messages"], 96)
        self.assertEqual(merged["basic_stats"]["total_messages"], 192)
        self.assertEqual(merged["group_info"]["active_speakers"], 6)
        self.assertEqual(merged["group_info"]["merged_count"], 2)
        self.assertEqual(len(self.command("reports", "--type", "group")), 2)

    def test_word_scope_and_pagination(self):
        path = f"reports/{self.ids['merged']}/word-sentences"
        result = request(self.client, path, word="骑行", limit=5, offset=1)
        self.assertEqual(result["total"], 96)
        self.assertEqual(len(result["sentences"]), 5)
        self.assertEqual(result["loaded"], 6)
        self.assertTrue(result["has_more"])
        self.assertEqual(len({s["chat_name"] for s in result["sentences"]}), 2)
        self.assertEqual(request(self.client, path, word="%")["total"], 0)
        path = f"reports/{self.ids['duo']}/word-sentences"
        self.assertEqual(request(self.client, path, word="骑行", group="received")["total"], 24)
        self.assertEqual(request(self.client, path, word="骑行", group="sent")["total"], 24)

    def test_reimport_and_manifest(self):
        qq = self.root / "qq"
        data = json.loads((qq / "0.json").read_text(encoding="utf8"))
        batch = self.root / "split"
        batch.mkdir()
        (batch / "manifest.json").write_text(json.dumps(dict(chatInfo=data['chatInfo'],
            chunks=[{"relativePath": "chunk.json"}])), encoding="utf8")
        (batch / "chunk.json").write_text(json.dumps(data["messages"]), encoding="utf8")
        for folder in (batch, qq, self.root / "wechat"):
            result = self.command("import", "wechat" if folder.name == "wechat" else "qq", str(folder))
            self.assertEqual(result["imported_files"], 3 if folder == qq else 1)
            self.assertEqual(result["failed_files"], 0)
            self.assertEqual(result["total_messages"], 0)
        self.assertEqual(self.command("stats")["total_messages"], 292)

    def test_db_watcher_and_integrity(self):
        people = request(self.client, 'users')
        person = people[0]
        uid = person["id"]
        with closing(sqlite3.connect(self.db)) as db:
            try:
                db.execute("UPDATE users SET real_name = '新名字' WHERE id=?", (uid,))
                db.commit()
                fresh = request(self.client, 'users')
                self.assertEqual(next(x for x in fresh if x["id"] == uid)["real_name"], '新名字')
                self.assertEqual(self.client.delete(f'/api/database/users/rows/{uid}').status_code, 409)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            finally:
                db.execute("UPDATE users SET real_name=? WHERE id=?", (person["real_name"], uid))
                db.commit()

    def test_report_query_plan(self):
        with closing(sqlite3.connect(self.db)) as db:
            for key, where in (('recent', ''), ('kind_recent', "WHERE report_type='duo'")):
                plan = db.execute(f"EXPLAIN QUERY PLAN SELECT id FROM reports {where} "
                                  "ORDER BY generated_at DESC, id DESC LIMIT 12").fetchall()
                self.assertIn("idx_reports_" + key, str(plan))
                self.assertNotIn("TEMP B-TREE", str(plan))

    def test_legacy_database_upgrade(self):
        from core.database import DatabaseManager
        path = self.root / "legacy.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE chat_messages(id INTEGER PRIMARY KEY, user_id INTEGER, "
                       "chat_type TEXT, platform TEXT, timestamp TEXT, message_type TEXT)")
            db.execute("INSERT INTO chat_messages(id) VALUES (1)")
            db.commit()
            for _ in range(2):
                DatabaseManager(str(path)).ensure_initialized()
            self.assertEqual(db.execute("SELECT id,source_id FROM chat_messages").fetchall(), [(1, None)])

    def test_cli_chat_json(self):
        out = self.root / "json"
        self.assertEqual(self.command("candidates", "private-json")["count"], 2)
        for args, expected in [(("--all-private",), [4, 96]), (("--groups", *[
            item["group_key"] for item in self.command("candidates", "group-json")["groups"]]), [96, 96])]:
            result = self.command("export", *args, "-o", str(out))
            self.assertEqual(result['file_count'], 2)
            index = json.loads(Path(result['index_file']).read_text(encoding='utf8'))
            self.assertEqual(sorted(item["message_count"] for item in index["files"]), expected)
            for info in index['files']:
                doc = json.loads(Path(info["file_path"]).read_text(encoding='utf8'))
                self.assertEqual(len(doc["messages"]), info["message_count"])
                counts = doc["conversation"]["sender_counts"]
                if doc["conversation"]["type"] == "group":
                    self.assertEqual(counts["me"], 16)
                    self.assertEqual(len(doc["participants"]), 6)
                else:
                    self.assertEqual(counts["me"], counts["contact"])

    def test_cli_stdout_and_file(self):
        out = self.root / "duo.json"
        cmd = [sys.executable, "cli.py", "--db", str(self.db), "show", self.ids["duo"], "-o", str(out)]
        result = subprocess.run(cmd, capture_output=True, encoding="utf8", timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["file"], str(out))
        self.assertEqual(json.loads(out.read_text(encoding="utf8"))["report_id"], self.ids["duo"])
        with self.assertRaises(FileExistsError):
            self.command("show", self.ids["duo"], "-o", str(out))

    def test_invalid_input(self):
        for path in ('duo/report', 'group/report', 'reports/generate'):
            r = self.client.post('/api/' + path, json={"start_date": "2025-01-02", "end_date": "2025-01-01"})
            self.assertEqual(r.status_code, 400)
        bad = dict(start_date="2025-01-01", end_date="2025-01-31", group_user_ids=list(range(1, 22)))
        self.assertEqual(self.client.post('/api/group/report', json=bad).status_code, 400)
        self.assertEqual(self.client.get('/api/reports/absent').status_code, 404)
        with self.assertRaises(ValueError):
            self.command("report", "duo", "--start", "2025-01-01", "--end", "2025-12-31")
        with self.assertRaises(ValueError):
            self.command("import", "qq", str(self.root / "missing"))

    def test_desktop_report_only_routes(self):
        import desktop_server
        from flask import Flask
        # Build a fresh app because Flask locks registered handlers after the first request.
        app = Flask("desktop-bridge")
        app.add_url_rule("/settings", view_func=lambda: "web settings", endpoint="settings")
        app.add_url_rule("/report-view/abc", view_func=lambda: "report", endpoint="report")
        app.add_url_rule("/api/stats", view_func=lambda: "stats", endpoint="stats")
        server, info = desktop_server.make_bridge(app)
        self.addCleanup(server.server_close)
        client = app.test_client()
        headers = {"X-Chat-Session": info["token"]}
        self.assertEqual(client.get("/api/stats").status_code, 403)
        self.assertEqual(client.get("/api/stats", headers=headers).status_code, 200)
        self.assertEqual(client.get("/settings", headers=headers).status_code, 404)
        self.assertEqual(client.get("/report-view/abc", headers=headers).status_code, 200)
        self.assertNotIn("qce_token", client.get("/api/desktop/paths", headers=headers).get_json())

    def test_single_contact_upload_opt_in(self):
        import bz2
        from web.app import upload_export_files_to_remote
        dest = self.root / "single"
        person = next(x for x in self.command("candidates", "private-json")["candidates"] if x["total_messages"] == 96)
        result = self.command("export", "--person", person["person_key"], "-o", str(dest))
        with patch("web.app.requests.post") as post:
            self.assertIsNone(upload_export_files_to_remote(result, {}))
            post.assert_not_called()
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"task_id": "dummy"}
            opts = dict(remote_ai=dict(enabled=True, token="dummy", url="https://example.invalid/"))
            uploaded = upload_export_files_to_remote(result, opts)
            self.assertEqual(uploaded["uploaded_count"], 1)
            self.assertEqual(bz2.decompress(post.call_args.kwargs["files"]["file"][1]), Path(result["file_path"]).read_bytes())
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            post.return_value.status_code = 307
            self.assertEqual(upload_export_files_to_remote(result, opts)["uploaded_count"], 0)

    def test_native_tools_contracts(self):
        from parsers.qce_client import QCEError
        self.assertEqual(request(self.client, "parse/qq-remark", {"remark":"张三2025"})["result"]["real_name"], "张三")
        with patch("web.app.launch_qce", side_effect=QCEError("QQ 正在运行")) as launch:
            res = self.client.post("/api/qce/launch", json={"kill_qq": False})
            self.assertTrue(res.get_json()["need_kill_qq"])
            launch.assert_called_once_with(kill_qq=False)
        with patch("web.app.MoectMCPClient") as mcp:
            client = mcp.return_value.__enter__.return_value
            client.history_status.return_value = {"revision": 42}
            client.refresh_history.return_value = {"updated": True}
            self.assertTrue(request(self.client, "moect/refresh", {"timeout": 45})["result"]["updated"])
            client.refresh_history.assert_called_once_with(42, timeout=45)
        with patch("web.app.QCESyncEngine") as engine:
            engine.return_value.sync.return_value = dict(sessions_done=1,sessions_total=1,messages_imported=1,errors=0)
            for scope, types in (("friends", [1]), ("groups", [2]), ("selected", None)):
                queued = request(self.client, "qce/sync", {"scope": scope, "session_keys":["test"]})
                wait_task(self.client, "import", queued)
                kwargs = engine.return_value.sync.call_args.kwargs
                self.assertEqual(kwargs["chat_types"],types)
                self.assertEqual(kwargs["session_keys"],["test"] if scope == "selected" else None)

    def test_sync_contracts_offline(self):
        result = dict(sessions_done=1, sessions_total=1, messages_imported=3, messages_duplicated=1, errors=0)
        for name, target in (("moect", "MoectSyncEngine"), ("qce", "QCESyncEngine")):
            with patch("web.app." + target) as engine:
                engine.return_value.sync.return_value = result
                self.assertEqual(self.command("sync", name)["total_messages"], 3)
                self.assertTrue(engine.return_value.sync.call_args.kwargs["incremental"])

    def test_personal_ai_uses_counts_only(self):
        from reports.generator import UnifiedReportGenerator
        from analyzers.ai_analyzer import AIConfigManager
        settings = {"model": "test", "api_key": "synthetic", "base_url": "https://example.invalid/v1"}
        with patch.object(AIConfigManager, "load_config", return_value=settings), patch("requests.Session.post") as post:
            post.return_value.json.return_value = {"choices": [{"message": {"content": "示例点评"}}]}
            result = UnifiedReportGenerator._perform_ai_analysis({"total_messages": 42, "name": "sensitive"})
            self.assertEqual(result, {"summary": "示例点评"})
            self.assertEqual(post.call_args.args[0], "https://example.invalid/v1/chat/completions")
            self.assertNotIn("sensitive", str(post.call_args.kwargs["json"]))

    def test_image_batches_preserve_previous_export(self):
        from reports.images import write_images
        png = Path("static/images/app-icon-192.png").read_bytes()
        file = {"filename": "../a.png", "data": base64.b64encode(png).decode()}
        first, saved = write_images('个人年报', 'CON', [file])
        second, _ = write_images('个人年报', 'CON', [file])
        self.assertNotEqual(first, second)
        self.assertEqual(Path(saved[0]).parent, first)
        with self.assertRaises(ValueError):
            write_images('个人年报', first.name, [file, {"data": "foo"}], clean=False)
        with self.assertRaises(FileExistsError):
            write_images('个人年报', first.name, [file], clean=False)
        self.assertEqual(Path(saved[0]).read_bytes(), png)

    def test_cli_generates_personal(self):
        result = self.command("report", "personal", "--start", "2025-12-31", "--end", "2025-12-31")
        doc = self.command("show", result["report_id"])
        self.assertEqual(doc["basic_stats"]["total_messages"], 4)
        self.assertEqual(doc["basic_stats"]["active_days"], 1)
