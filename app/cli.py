"""命令行入口：中枢的所有操作都在这里。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from app import db
from app.agents import analyst, learner, qc, scorer, writer
from app.config import DATA_DIR
from app.hub import heal, health, tasks
from app.hub import state as S
from app.hub.runner import drain_queue
from app.hub.scheduler import default_scheduler

DEMO_DB = DATA_DIR / "demo.db"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _print(title: str, payload) -> None:
    print(f"\n=== {title} ===")
    if isinstance(payload, (dict, list)):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload)


# ---------- 基础命令 ----------

def cmd_init(args) -> None:
    path = db.init_db()
    _print("数据库已初始化", str(path))


def cmd_seed(args) -> None:
    topic_id = f"T-{_stamp()}-001"
    content_id = f"C-{_stamp()}-001"
    brief = {
        "goal": "拉新",
        "audience": "刚开始做内容、还没跑通闭环的人",
        "single_point": "先跑通一条窄闭环，再扩平台",
        "hook": "你缺的不是工具，是一条能重复的流程",
        "support": ["10 条内容实测", "返工原因集中在 Brief 含糊"],
        "cta": "评论区回复「清单」",
        "must_include": [],
        "must_exclude": ["竞品名", "收益承诺"],
    }
    with db.session() as con:
        con.execute(
            "INSERT OR REPLACE INTO topics(id, title, claim, pillar, source_note, status, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (topic_id, "先跑通一条窄闭环", "先跑通一条窄闭环，再扩平台", "内容方法论",
             "自家评论区高频提问", "draft", db.now()),
        )
        con.execute(
            "INSERT OR REPLACE INTO contents(id, topic_id, platform, format, brief_json, status, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (content_id, topic_id, args.platform, "video",
             json.dumps(brief, ensure_ascii=False), "draft", db.now()),
        )
    _print("已写入示例选题与内容", {"topic_id": topic_id, "content_id": content_id})


def cmd_score(args) -> None:
    _print("选题打分", scorer.score_topic(args.topic))


def cmd_write(args) -> None:
    _print("脚本生成", writer.write_script(args.content))


def cmd_qc(args) -> None:
    _print("质检与风险闸门", qc.check(args.content))


def cmd_report(args) -> None:
    _print("复盘报告", analyst.weekly_report())


def cmd_learn(args) -> None:
    _print("Muse 提案", learner.learn())


def cmd_approve(args) -> None:
    _print("提案已批准（请手动修改对应规则文件）", learner.approve(args.id, by=args.by))


def cmd_health(args) -> None:
    report = health.report()
    _print("中枢健康报告", report)
    if not report["healthy"]:
        sys.exit(1)


def cmd_pause(args) -> None:
    heal.pause(args.reason)
    _print("已暂停", {"reason": args.reason})


def cmd_resume(args) -> None:
    heal.resume()
    _print("已恢复", {})


def cmd_tasks(args) -> None:
    _print("任务统计", tasks.stats())
    _print("死信任务", tasks.dead_letters())


def cmd_run(args) -> None:
    default_scheduler().run_forever()


# ---------- 端到端演示 ----------

def cmd_demo(args) -> None:
    """离线跑通全流程：无需任何密钥，使用 Mock 引擎。"""
    path = db.init_db(DEMO_DB)
    _print("1) 演示库", str(path))

    topic_id = f"T-{_stamp()}-001"
    content_id = f"C-{_stamp()}-001"
    brief = {
        "goal": "拉新",
        "audience": "刚开始做内容、还没跑通闭环的人",
        "single_point": "先跑通一条窄闭环，再扩平台",
        "hook": "你缺的不是工具，是一条能重复的流程",
        "support": ["10 条内容实测", "返工原因集中在 Brief 含糊"],
        "cta": "评论区回复「清单」",
        "must_include": [],
        "must_exclude": ["竞品名", "收益承诺"],
    }
    with db.session(DEMO_DB) as con:
        con.execute(
            "INSERT OR REPLACE INTO topics(id, title, claim, pillar, source_note, status, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (topic_id, "先跑通一条窄闭环", "先跑通一条窄闭环，再扩平台", "内容方法论",
             "自家评论区高频提问", "draft", db.now()),
        )
        con.execute(
            "INSERT OR REPLACE INTO contents(id, topic_id, platform, format, brief_json, status, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (content_id, topic_id, "douyin", "video",
             json.dumps(brief, ensure_ascii=False), "draft", db.now()),
        )
    _print("2) 写入选题与内容", {"topic_id": topic_id, "content_id": content_id})

    _print("3) 选题打分（Grok/Mock）", scorer.score_topic(topic_id, db=DEMO_DB))
    written = writer.write_script(content_id, db=DEMO_DB)
    _print("4) 脚本生成", written)
    _print("5) 质检 + 风险闸门", qc.check(content_id, db=DEMO_DB))

    with db.session(DEMO_DB) as con:
        con.execute(
            "INSERT INTO metrics(content_id, window, impressions, clicks, ctr, finish_rate, "
            "likes, comments, saves, shares, followers_gained, source, captured_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (content_id, "24h", 12000, 900, 0.075, 0.42, 320, 48, 210, 35, 120,
             "demo", db.now()),
        )
    _print("6) 指标录入", {"content_id": content_id, "impressions": 12000})

    _print("7) 复盘报告", analyst.weekly_report(db=DEMO_DB))
    _print("8) Muse 提案（需人工批准）", learner.learn(db=DEMO_DB))

    for step in ("score", "write", "qc"):
        tasks.enqueue(step, topic_id=topic_id, content_id=content_id,
                      key_parts=("demo", step), db=DEMO_DB)
    _print("9) 队列消费", {"processed": drain_queue(db=DEMO_DB), "stats": tasks.stats(db=DEMO_DB)})

    _print("10) 健康报告", health.report(db=DEMO_DB))

    heal.pause("demo", db=DEMO_DB)
    _print("11) 一键暂停演示", {"paused": heal.paused(db=DEMO_DB),
                              "claim_while_paused": tasks.claim(db=DEMO_DB)})
    heal.resume(db=DEMO_DB)
    _print("12) 已恢复", {"paused": heal.paused(db=DEMO_DB)})
    print("\n演示完成：全流程在无密钥、无外部依赖的情况下跑通。")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="app.cli", description="AI 自媒体运营中枢")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="初始化数据库").set_defaults(fn=cmd_init)

    s = sub.add_parser("seed", help="写入示例选题与内容")
    s.add_argument("--platform", default="douyin")
    s.set_defaults(fn=cmd_seed)

    s = sub.add_parser("score", help="选题打分")
    s.add_argument("--topic", required=True)
    s.set_defaults(fn=cmd_score)

    s = sub.add_parser("write", help="生成脚本")
    s.add_argument("--content", required=True)
    s.set_defaults(fn=cmd_write)

    s = sub.add_parser("qc", help="质检与风险闸门")
    s.add_argument("--content", required=True)
    s.set_defaults(fn=cmd_qc)

    sub.add_parser("report", help="生成复盘报告").set_defaults(fn=cmd_report)
    sub.add_parser("learn", help="Muse 经验沉淀（产出提案）").set_defaults(fn=cmd_learn)

    s = sub.add_parser("approve", help="批准一条 Muse 提案")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--by", default="owner")
    s.set_defaults(fn=cmd_approve)

    sub.add_parser("health", help="中枢健康报告").set_defaults(fn=cmd_health)

    s = sub.add_parser("pause", help="一键暂停")
    s.add_argument("--reason", default="manual")
    s.set_defaults(fn=cmd_pause)

    sub.add_parser("resume", help="恢复运行").set_defaults(fn=cmd_resume)
    sub.add_parser("tasks", help="任务统计与死信").set_defaults(fn=cmd_tasks)
    sub.add_parser("run", help="启动调度循环").set_defaults(fn=cmd_run)
    sub.add_parser("demo", help="离线端到端演示（无需密钥）").set_defaults(fn=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
