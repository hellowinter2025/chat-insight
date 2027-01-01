"""Acceptance test of the installed app, from a new profile outside the installation directory."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from contextlib import closing
from PIL import Image, ImageStat
from tests.sample import fixture


def check(install, work):
    work.mkdir(exist_ok=False, parents=True)
    fixture(work)
    profile = work / '模拟数据'
    env = dict(os.environ, CHAT_INSIGHT_HOME=str(profile), CHAT_INSIGHT_OFFLINE='1',
               PATH=str(Path(os.environ['SystemRoot']) / 'System32'), PYTHONPATH='',
               PYTHONHOME=str(work / 'no_python'), DOTNET_ROOT=str(work / 'no_dotnet'))
    cmd = install / 'chat-insight.cmd'

    def run(*args, expected=0):
        result = subprocess.run([str(cmd), *map(str,args)], capture_output=True,
                                encoding='utf-8', env=env, cwd=work, timeout=220)
        assert result.returncode == expected, (args,result.stdout,result.stderr[-1800:])
        if expected == 0:
            return json.loads(result.stdout)

    assert run("stats")["total_messages"] == 0
    for source in ('qq', 'wechat'):
        run("import",source,source)
        run("import",source,source)
    stats = run("stats")
    assert [stats[k] for k in ('total_messages','active_days','total_users')] == [292,97,4], stats
    print("Installed import, idempotence and stats OK", flush=True)
    person = next(x['user_id'] for x in run("candidates","duo")['candidates'] if x['platform']=='qq')
    groups = [x['user_id'] for x in run("candidates","group")['candidates']]
    assert len(groups) == 2
    cases = {'personal': ['personal'], 'duo': ['duo','--contact',person],
             'group':['group','--groups',groups[0]],'merged':['group','--groups',*groups]}
    ids = {}
    for key, selector in cases.items():
        rid = run("report",*selector,"--start","2025-01-01","--end","2025-12-31")["report_id"]
        ids[key] = rid
        run("show",rid,"-o",key+".json")
        data = json.loads((work / (key+".json")).read_text(encoding="utf8"))
        assert data["basic_stats"]["total_messages"] == dict(personal=292,duo=96,group=96,merged=192)[key]
        pdf = work / (key+".pdf")
        run("render",rid,"--pdf",pdf.name)
        assert pdf.read_bytes().startswith(b'%PDF') and pdf.stat().st_size>20000
        run("render",rid,"--pdf",pdf.name, expected=1)
        images = run("render",rid,"--images","图片")
        assert images["count"] == (9 if key in ("personal","duo") else 5)
        for f in images["files"]:
            assert work/'图片' in Path(f).parents
            with Image.open(f) as im:
                im.load()
                assert im.width >= 1080 and im.height >= 1080 and max(ImageStat.Stat(im).stddev[:3]) > 8
        print(f"{key} report, JSON, PDF, overwrite protection and {images['count']} images OK", flush=True)
    (work / "ids.json").write_text(json.dumps(ids), encoding="utf8")
    assert len(run("reports")) == 4
    exported = run("export","--all-private","-o","聊天原文")
    assert exported["file_count"] == 2
    with closing(sqlite3.connect(profile / 'chat_analyzer.db')) as db:
        assert db.execute("pragma integrity_check").fetchone()[0] == 'ok'
        assert db.execute("pragma foreign_key_check").fetchall() == []
    assert not list(install.rglob("*.db"))
    print("Installed history, raw exports, SQLite integrity and profile isolation PASS",flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('install', type=Path)
    p.add_argument('work', type=Path)
    args = p.parse_args()
    check(args.install.resolve(),args.work.resolve())
