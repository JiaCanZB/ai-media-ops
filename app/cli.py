"""命令行入口：中枢的所有操作都在这里。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp

from app import db
from app.agents import analyst, learner, qc, scorer, trend, writer
from app.config import DATA_DIR
from app.hub import decisions, group_workflow, heal, health, project_agents, tasks
from app.hub import state as S
from app.hub.runner import drain_queue
from app.hub.scheduler import default_scheduler
from app.tools import hub_router

DEMO_DIR = DATA_DIR / "demos"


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
    _print("选题打分", scorer.score_topic(args.topic, tool=args.tool))


def cmd_write(args) -> None:
    _print("脚本生成", writer.write_script(args.content, tool=args.tool))


def cmd_qc(args) -> None:
    _print("质检与风险闸门", qc.check(args.content, tool=args.tool))


def _report_week(value: str) -> str:
    try:
        analyst.week_bounds(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def cmd_report(args) -> None:
    _print("复盘报告", analyst.weekly_report(tool=args.tool, week=args.week))


def cmd_trend(args) -> None:
    try:
        report = trend.weekly_trend(platform=args.platform, window=args.window,
                                    source=args.source, week=args.week)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_learn(args) -> None:
    _print("规则迭代提案", learner.learn(tool=args.tool))


def cmd_tools(args) -> None:
    _print("中枢三 AI 工具清单（GrokBot / Muse / DeepSeek / Mock）", hub_router.tool_catalog())


def cmd_traces(args) -> None:
    _print("Super-Agent 执行追踪（Traces）", hub_router.recent_traces(limit=args.limit))


def cmd_note(args) -> None:
    nid = tasks.append_thread_note(args.text, task_id=args.task or "", content_id=args.content or "", author=args.by)
    _print("已写入线程直通指令", {"note_id": nid, "task_id": args.task, "content_id": args.content})


def cmd_compare(args) -> None:
    step = args.step
    selected = tuple(t.strip() for t in args.tools.split(",") if t.strip()) if args.tools else hub_router.PEER_TOOLS
    if step == "score":
        if not args.topic:
            raise ValueError("compare --step score 需要传入 --topic")
        res = {t: scorer.score_topic(args.topic, tool=t) for t in selected}
    elif step == "write":
        if not args.content:
            raise ValueError("compare --step write 需要传入 --content")
        res = {t: writer.write_script(args.content, tool=t) for t in selected}
    elif step == "qc":
        if not args.content:
            raise ValueError("compare --step qc 需要传入 --content")
        res = {t: qc.check(args.content, tool=t) for t in selected}
    else:
        raise ValueError(f"暂不支持对照的环节：{step}")
    _print(f"中枢多工具对照赛马（{step}）", res)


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
    """在独立目录演示流程；无密钥的干净环境使用 Mock。"""
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = Path(mkdtemp(prefix="run-", dir=DEMO_DIR))
    demo_db = db.init_db(run_dir / "demo.db")
    _print("1) 演示库", str(demo_db))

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
    with db.session(demo_db) as con:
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

    _print("3) 选题打分（中枢工具路由）", scorer.score_topic(topic_id, db=demo_db))
    written = writer.write_script(content_id, db=demo_db)
    _print("4) 脚本生成", written)
    _print("5) 质检 + 风险闸门", qc.check(content_id, db=demo_db))

    with db.session(demo_db) as con:
        con.execute(
            "INSERT INTO metrics(content_id, window, impressions, clicks, ctr, finish_rate, "
            "likes, comments, saves, shares, followers_gained, source, captured_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (content_id, "24h", 12000, 900, 0.075, 0.42, 320, 48, 210, 35, 120,
             "demo", db.now()),
        )
    _print("6) 指标录入", {"content_id": content_id, "impressions": 12000})

    _print("7) 复盘报告", analyst.weekly_report(db=demo_db, export_path=run_dir / "weekly_report.md"))
    _print("8) 规则迭代提案（随结果交付，未生效）", learner.learn(db=demo_db, export_path=run_dir / "proposals.md"))
    _print("8b) 三工具对照赛马（GrokBot vs Muse vs DeepSeek）", {
        "grokbot": scorer.score_topic(topic_id, tool="grokbot", db=demo_db)["engine"],
        "muse": scorer.score_topic(topic_id, tool="muse", db=demo_db)["engine"],
        "deepseek": scorer.score_topic(topic_id, tool="deepseek", db=demo_db)["engine"],
        "catalog": hub_router.tool_catalog(db=demo_db),
        "traces_count": len(hub_router.recent_traces(limit=50, db=demo_db)),
    })

    for step in ("score", "write", "qc"):
        tasks.enqueue(step, topic_id=topic_id, content_id=content_id,
                      key_parts=("demo", step), db=demo_db)
    _print("9) 队列消费", {"processed": drain_queue(db=demo_db), "stats": tasks.stats(db=demo_db)})

    _print("10) 健康报告", health.report(db=demo_db))

    heal.pause("demo", db=demo_db)
    _print("11) 一键暂停演示", {"paused": heal.paused(db=demo_db),
                              "claim_while_paused": tasks.claim(db=demo_db)})
    heal.resume(db=demo_db)
    _print("12) 已恢复", {"paused": heal.paused(db=demo_db)})
    print(f"\n演示完成：数据库、周报和提案保存在 {run_dir}。")


def cmd_workflow_demo(args) -> None:
    try:
        result = group_workflow.run_workflow(
            args.scenario, max_reworks=args.max_reworks,
            worker_counts=dict(args.workers), decision_backend=args.decision_backend,
            decision_case=args.decision_case,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    _print("五组离线工作流", result)


def workflow_workers(value: str) -> tuple[str, int]:
    group, _, count = value.partition("=")
    if group not in group_workflow.ROLES or count not in ("1", "2"):
        raise argparse.ArgumentTypeError("请提供 组名=执行人数，例如 creative=1")
    return group, int(count)


def cmd_project_demo(args) -> None:
    try:
        result = project_agents.run_project_demo(
            args.scenario, decision_backend=args.decision_backend, decision_case=args.decision_case,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    _print("三层多组项目演示", result)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="app.cli", description="AI 自媒体运营中枢")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="初始化数据库").set_defaults(fn=cmd_init)

    s = sub.add_parser("seed", help="写入示例选题与内容")
    s.add_argument("--platform", default="douyin")
    s.set_defaults(fn=cmd_seed)

    s = sub.add_parser("score", help="选题打分")
    s.add_argument("--topic", required=True)
    s.add_argument("--tool", default=None, help="指定中枢 AI 工具（grokbot | muse | deepseek | mock）")
    s.set_defaults(fn=cmd_score)

    s = sub.add_parser("write", help="生成脚本")
    s.add_argument("--content", required=True)
    s.add_argument("--tool", default=None, help="指定中枢 AI 工具（grokbot | muse | deepseek | mock）")
    s.set_defaults(fn=cmd_write)

    s = sub.add_parser("qc", help="质检与风险闸门")
    s.add_argument("--content", required=True)
    s.add_argument("--tool", default=None, help="指定中枢 AI 工具（grokbot | muse | deepseek | mock）")
    s.set_defaults(fn=cmd_qc)

    s = sub.add_parser("report", help="生成复盘报告")
    s.add_argument("--week", type=_report_week, help="ISO 周，格式 YYYY-Www（默认当前 UTC 周）")
    s.add_argument("--tool", default=None, help="指定中枢 AI 工具（grokbot | muse | deepseek | mock）")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("trend", help="离线比较两个完整 UTC 周的涨粉变化")
    s.add_argument("--platform", required=True, help="平台代号，例如 douyin")
    s.add_argument("--window", required=True, help="固定观察窗口，例如 24h")
    s.add_argument("--source", required=True, help="本地指标来源代号")
    s.add_argument("--week", type=_report_week, help="目标 ISO 周，默认上一个完整 UTC 周")
    s.set_defaults(fn=cmd_trend)

    s = sub.add_parser("learn", help="经验沉淀（产出提案）")
    s.add_argument("--tool", default=None, help="指定中枢 AI 工具（grokbot | muse | deepseek | mock）")
    s.set_defaults(fn=cmd_learn)

    sub.add_parser("tools", help="查看中枢三套 AI 工具状态").set_defaults(fn=cmd_tools)

    s = sub.add_parser("traces", help="查看 Super-Agent 执行追踪")
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(fn=cmd_traces)

    s = sub.add_parser("note", help="向活跃任务注入线程直通补充指令")
    s.add_argument("--task", default="")
    s.add_argument("--content", default="")
    s.add_argument("--text", required=True)
    s.add_argument("--by", default="owner")
    s.set_defaults(fn=cmd_note)

    s = sub.add_parser("compare", help="GrokBot / Muse / DeepSeek 多工具对照赛马")
    s.add_argument("--step", required=True, choices=["score", "write", "qc"])
    s.add_argument("--topic", default=None)
    s.add_argument("--content", default=None)
    s.add_argument("--tools", default=None, help="逗号分隔，如 grokbot,muse,deepseek")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("approve", help="验收一条规则提案，登记批准记录")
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
    sub.add_parser("demo", help="端到端演示（无密钥环境用 Mock；每次运行隔离）").set_defaults(fn=cmd_demo)
    s = sub.add_parser("project-demo", help="三层多组离线演示，不调用外部服务")
    s.add_argument("--scenario", choices=project_agents.SCENARIOS, default="normal")
    s.add_argument("--decision-backend", choices=decisions.BACKENDS,
                   help="启用第二层离线判断，指定主模拟后端")
    s.add_argument("--decision-case", choices=decisions.CASES,
                   help="模拟后端建议，普通异常由 Super-Agent 裁决")
    s.set_defaults(fn=cmd_project_demo)
    s = sub.add_parser("workflow-demo", help="五组内容、复审与验收离线演示")
    s.add_argument("--scenario", choices=group_workflow.SCENARIOS, default="normal")
    s.add_argument("--max-reworks", type=int, help="最多自动返工次数，0–10")
    s.add_argument("--workers", action="append", type=workflow_workers, default=[],
                   metavar="GROUP=N", help="可重复使用；组名 data/creative/production/audit/acceptance")
    s.add_argument("--decision-backend", choices=decisions.BACKENDS)
    s.add_argument("--decision-case", choices=decisions.CASES)
    s.set_defaults(fn=cmd_workflow_demo)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
