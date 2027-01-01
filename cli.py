"""Chat Insight CLI. Run from the project directory. All successful output is JSON."""
import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from uuid import UUID


def parser():
    cli = argparse.ArgumentParser(description="Chat Insight · 本地聊天记录分析")
    cli.add_argument("--db", type=Path, help="使用指定 SQLite 文件，本次生效")
    sub = cli.add_subparsers(required=True, dest="command")
    sub.add_parser("stats", help="消息、会话、活跃天数与日期范围")
    load = sub.add_parser("import", help="从 QCE 或 Moect 导出目录导入")
    load.add_argument("platform", choices=["qq", "wechat"])
    load.add_argument("folder", type=Path)
    sync = sub.add_parser("sync", help="同步本机 Moect / QCE，默认增量")
    sync.add_argument("source", choices=["moect", "qce"])
    sync.add_argument("--full", action="store_true")
    candidates = sub.add_parser("candidates", help="查找报告对象 ID 或聊天导出键")
    candidates.add_argument("kind", choices=["duo", "group", "private-json", "group-json"])
    create = sub.add_parser("report", help="生成报告，返回报告 ID")
    create.add_argument("kind", choices=["personal", "duo", "group"])
    create.add_argument("--start", type=date.fromisoformat, required=True)
    create.add_argument("--end", type=date.fromisoformat, required=True)
    create.add_argument("--contact", type=int, help="双人报告的 user_id")
    create.add_argument("--groups", type=int, nargs="+", help="同平台的群聊 user_id 列表")
    create.add_argument("--ranking", type=int, default=20)
    create.add_argument("--ai", action="store_true", help="允许使用已配置的外部 AI 接口")
    ls = sub.add_parser("reports", help="列出历史报告")
    ls.add_argument("--type", choices=["personal", "duo", "group"])
    ls.add_argument("--limit", type=int, default=50)
    ls.add_argument("--offset", type=int, default=0)
    show = sub.add_parser("show", help="查看或保存完整报告 JSON")
    show.add_argument("id", type=UUID)
    show.add_argument("-o", "--output", type=Path)
    render = sub.add_parser("render", help="导出报告 PDF 或图片（安装版内置渲染器）")
    render.add_argument("id", type=UUID)
    output = render.add_mutually_exclusive_group(required=True)
    output.add_argument("--pdf", type=Path, help="保留原始信息的 PDF 文件路径")
    output.add_argument("--images", type=Path, help="图片保存根目录")
    render.add_argument("--privacy", choices=["mask", "initial", "real"], help="图片默认隐藏成员昵称和头像")
    render.add_argument("--channel", choices=["msedge", "chrome", "chromium"])
    export = sub.add_parser("export", help="将聊天原文导出为 JSON")
    mode = export.add_mutually_exclusive_group(required=True)
    mode.add_argument("--person", help="指定 person_key")
    mode.add_argument("--groups", nargs="+", help="指定 group_key 列表")
    mode.add_argument("--all-private", action="store_true")
    export.add_argument("--platform", choices=["qq", "wechat"])
    export.add_argument("--over", type=int, default=0, help="私聊消息数必须大于此值")
    export.add_argument("-o", "--output", type=Path, required=True)
    return cli


def request(client, path, body=None, **query):
    response = (client.post('/api/' + path, json=body) if body is not None
                else client.get('/api/' + path, query_string=query or None))
    result = response.get_json()
    if response.status_code >= 400 or isinstance(result, dict) and result.get("status") == "error":
        raise ValueError(result.get("message") or result.get("error") or str(response.status_code))
    return result


def wait_task(client, scope, task):
    while True:
        state = request(client, f"{scope}/progress/{task['task_id']}")
        if state.get("status") == "completed":
            return state
        if state.get("status") not in {"started", "processing", "running"}:
            raise RuntimeError(state.get("message") or "任务不存在")
        time.sleep(0.2)


def generate(client, args):
    if args.start > args.end:
        raise ValueError("开始日期不能晚于结束日期")
    if (args.kind == "duo") != bool(args.contact) or (args.kind == "group") != bool(args.groups):
        raise ValueError("双人报告只需 --contact，群聊报告只需 --groups，个人报告不接受这两项")
    if args.ai and args.kind == "group":
        raise ValueError("群聊报告不支持 AI 点评")
    if not 1 <= args.ranking <= 100 or args.kind == "group" and not 5 <= args.ranking <= 50:
        raise ValueError("排行人数范围为 1–100，群聊为 5–50")
    data = dict(type=args.kind, start_date=args.start.isoformat(), end_date=args.end.isoformat(),
                ranking_limit=args.ranking, enable_ai=args.ai)
    if args.kind == "personal":
        queued = request(client, "reports/generate", data)
        report_id = wait_task(client, "reports", queued)["result"]
    else:
        data.update(contact_id=args.contact, group_user_ids=args.groups)
        report_id = request(client, f"{args.kind}/report", data)["report_id"]
    return {"report_id": report_id, "type": args.kind, "path": f"/report-view/{report_id}"}


def run(client, args):
    cmd = args.command
    if cmd == "stats":
        return request(client, "stats/basic")
    if cmd == "import":
        task = request(client, f"import/{args.platform}", {"folder_path": str(args.folder.resolve())})
        return wait_task(client, "import", task)
    if cmd == "sync":
        task = request(client, f"{args.source}/sync", {"incremental": not args.full})
        return wait_task(client, "import", task)
    if cmd == "candidates":
        paths = {"duo": "duo/candidates", "group": "group/candidates",
                 "private-json": "export/candidates?min_messages=0", "group-json": "export/group-candidates"}
        return request(client, paths[args.kind])
    if cmd == "report":
        return generate(client, args)
    if cmd == "reports":
        if not 1 <= args.limit <= 500 or args.offset < 0:
            raise ValueError("limit 应为 1–500，offset 不能为负数")
        return request(client, "reports/list", type=args.type, limit=args.limit, offset=args.offset)
    if cmd == "show":
        report = request(client, f"reports/{args.id}")
        if not args.output:
            return report
        with args.output.open("x", encoding="utf8") as out:
            json.dump(report, out, ensure_ascii=False, indent=2)
        return {"file": str(args.output.resolve()), "report_id": str(args.id)}
    if cmd == "export":
        if args.over and not args.all_private:
            raise ValueError("--over 仅用于 --all-private")
        if args.over < 0 or args.person is not None and not args.person.strip():
            raise ValueError("请检查私聊筛选条件")
        task = request(client, "export/json", dict(
            export_mode="group" if args.groups else "private", group_keys=args.groups,
            platform=args.platform, person_key=args.person, output_dir=str(args.output.resolve()),
            min_messages=args.over))
        result = wait_task(client, "export", task)["result"]
        if result.get("missing_group_keys") or result.get("file_count") == 0:
            raise ValueError(f"未完全导出，请检查筛选条件和群聊键。{result}")
        return result
    raise ValueError("未知命令")


def initialize(database=None):
    # Set the database before importing modules that construct global managers.
    from core.config import config
    if database:
        config.database_override = str(database.resolve())
    from web.app import app, init_db
    init_db()
    return app


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    installed = Path(__file__).resolve().parents[1] / "ChatInsight.exe"
    if installed.is_file() and (installed.parent / "runtime/python.exe").is_file():
        # Resolve command paths at the caller, then operate on the same profile as the installed UI.
        for key, value in vars(args).items():
            if isinstance(value, Path):
                setattr(args, key, value.resolve())
        profile = Path(os.environ.get("CHAT_INSIGHT_HOME") or Path(os.environ["LOCALAPPDATA"]) / "ChatInsight").resolve()
        profile.mkdir(parents=True, exist_ok=True)
        os.environ["CHAT_INSIGHT_HOME"] = str(profile)
        os.chdir(profile)
    else:
        installed = None
    # Background workers may still log during interpreter shutdown.
    output, sys.stdout = sys.stdout, sys.stderr
    try:
        app = initialize(args.db)
        if args.command == "render" and installed and not args.channel:
            from reports.render import render_installed
            result = render_installed(installed, args)
        elif args.command == "render":
            from reports.render import render
            result = render(app, args)
        else:
            result = run(app.test_client(), args)
        print(json.dumps(result, ensure_ascii=False), file=output)
        return 1 if isinstance(result, dict) and (result.get('failed_files') or result.get('errors')) else 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
