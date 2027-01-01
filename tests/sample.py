"""Deterministic fictitious exports. No live client, account or network required."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from cli import initialize, request, wait_task


def fixture(root):
    for name in ("qq", "wechat"):
        (root / name).mkdir(exist_ok=True)
    for i, name in enumerate(("小林", "周末骑行社", "山海读书会")):
        chat = dict(name=name, selfUin="93000001", type="group" if i else "private",
                    groupCode=str(95000000 + i), peerUin="93000002")
        messages = []
        for j in range(96):
            speaker = j % (6 if i else 2)
            nick = ["星河", "小林", "阿夏", "柠檬", "南风", "木棉"][speaker]
            dt = datetime(2025, 1, 1) + timedelta(days=j*3, hours=(j*7 + i) % 24, minutes=j % 60)
            text = ["周末一起骑行吧", "今天的晚霞很美", "我们去山顶看日出", "骑行路线已经准备好了"][j % 4]
            messages.append(dict(msgId=f"100{i}{j:04}", timestamp=int(dt.timestamp()),
                                 senderUin=str(93000001 + speaker), sendNickName=nick, sendMemberName=nick,
                                 type="text", content={"text": text}))
        (root / 'qq' / f'{i}.json').write_text(json.dumps(dict(chatInfo=chat, messages=messages),
                                                           ensure_ascii=False), encoding="utf8")
    meta = dict(application="Moect", session="wxid_synthetic", name="夏天")
    msgs = [dict(kind="text", server_id=str(501+i), is_sender=i % 2 == 0, text="假期一起骑行",
                 create_time=int(datetime(2025, 12, 31, 23, 59, 56+i).timestamp())) for i in range(4)]
    (root / 'wechat' / 'wx.json').write_text(json.dumps(dict(metadata=meta, messages=msgs)), encoding="utf8")


def populate(root):
    fixture(root)
    app = initialize(root / "sample.db")
    from core.config import config
    # Never persist a tester's local settings or credentials in sample artifacts.
    from copy import deepcopy
    config.config = deepcopy(config.default_config)
    config.config["export"] = {"images": str(root / "images")}
    client = app.test_client()
    for name in ("qq", "wechat"):
        start = request(client, "import/" + name, dict(folder_path=str(root / name)))
        wait_task(client, "import", start)
    return app


def generate_reports(client):
    period = dict(start_date="2025-01-01", end_date="2025-12-31")
    duo = next(x for x in request(client, "duo/candidates")["candidates"] if x["platform"] == "qq")
    groups = [x["user_id"] for x in request(client, "group/candidates")["candidates"]]
    task = request(client, "reports/generate", {**period, "type": "personal"})
    reports = {"personal": wait_task(client, "reports", task)["result"]}
    reports["duo"] = request(client, "duo/report", dict(**period, contact_id=duo["user_id"]))["report_id"]
    for label, ids in (("group", groups[:1]), ("merged", groups)):
        reports[label] = request(client, "group/report", dict(**period, group_user_ids=ids))["report_id"]
    return reports


if __name__ == "__main__":
    import sys
    target = Path(sys.argv[1]).resolve()
    target.mkdir(exist_ok=False, parents=True)
    application = populate(target)
    with patch("analyzers.group_report_generator._prewarm_avatars_async"):
        client = application.test_client()
        print(request(client, "stats/basic"))
        ids = generate_reports(client)
        print(ids)
        for kind, rid in ids.items():
            result = request(client, "reports/" + rid)
            print(kind, str(result.get("basic_stats"))[:420], str(result.get("group_info"))[:200])
        (target / 'ids.json').write_text(json.dumps(ids), encoding="utf8")
