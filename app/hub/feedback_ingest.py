"""Read verified local collection Markdown and return an offline creative brief."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from datetime import datetime

FENCE = chr(96) * 3
LIMIT = 2_000_000
KEYS = ("platform", "account", "role", "cohort", "start", "end", "observed")
RATIOS = (("new_follows_window", "unique_viewers_window", "follows_per_1000_unique_viewers"),
          ("video_likes_window", "video_views_window", "likes_per_1000_views"))


def raw_read(path: Path) -> bytes:
    with path.open("rb") as f:
        raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("文件超过上限")
    return raw


def envelope(raw: bytes, kind: str) -> dict:
    data = raw.decode("utf-8")
    separator, ending = "\n" + FENCE + "json\n", "\n" + FENCE + "\n"
    if data.count(separator) != 1 or not data.endswith(ending):
        raise ValueError("缺少唯一的 Markdown JSON 数据区")
    obj = json.loads(data.split(separator, 1)[1][:-len(ending)])
    if (obj.get("schema") != 1 or obj.get("kind") != kind
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", obj["project"])
            or not re.fullmatch(r"[0-9a-f]{64}", obj["revision"])):
        raise ValueError("项目或产物契约不匹配")
    return obj


def ref(name: str, raw: bytes) -> dict:
    return {"file": name, "sha256": hashlib.sha256(raw).hexdigest()}


def receive(transfer: Path) -> tuple[dict, dict]:
    obj = envelope(raw_read(transfer), "02-transfer")
    handoff = obj["data"]
    if handoff.get("status") != "ready_for_ops":
        raise ValueError("交接未就绪")
    path = transfer.with_name("01-snapshot.md")
    raw = raw_read(path)
    snapshot_ref = ref(path.name, raw)
    if snapshot_ref != handoff["snapshot"]:
        raise ValueError("快照文件或摘要不匹配")
    v = envelope(raw, "01-snapshot")
    if (obj["project"], obj["revision"]) != (v["project"], v["revision"]):
        raise ValueError("项目或修订不匹配")
    if v["data"]["mode"] != handoff["mode"] or handoff["mode"] not in ("import", "sample"):
        raise ValueError("采集模式不匹配")
    return v, snapshot_ref


def analyze(data: dict) -> dict:
    groups = {}
    rows = data["records"]
    for row in rows:
        if row["role"] not in {"owned", "benchmark"}:
            raise ValueError("账号类型无效")
        if row["kind"] != ("fixture" if data["mode"] == "sample" else
                           "authorized_export" if row["role"] == "owned" else "public_observation"):
            raise ValueError("来源类型无效")
        if not re.fullmatch(r"metric-[0-9a-f]{64}", row["evidence"]):
            raise ValueError("证据引用格式无效")
        if row["role"] != "owned" or row["cohort"] not in ("organic", "paid"):
            continue
        # 同平台、账号、时点、流量口径、作品和来源才配对。
        key = tuple(row[k] for k in KEYS) + (row["provenance"]["source"], row.get("content_id", ""))
        group = groups.setdefault(key, {})
        if row["definition"] in group:
            raise ValueError("重复的口径")
        group[row["definition"]] = row
    baselines = []
    for group in groups.values():
        for n, d, metric in RATIOS:
            if n not in group or d not in group:
                continue
            a, b = group[n], group[d]
            x, y = a["value"], b["value"]
            if type(x) is int and type(y) is int and x >= 0 and y > 0:
                baselines.append({**{k: a[k] for k in KEYS}, "content_id": a.get("content_id"),
                                  "metric": metric, "value": round(1000*x/y, 4),
                                  "evidence": [a["evidence"], b["evidence"]]})
    return {"coverage": len(rows), "missing": sum(r["value"] is None for r in rows),
            "benchmark": sum(r["role"] == "benchmark" for r in rows),
            "isolated": len(data["isolated"]), "baselines": baselines,
            "limits": "只配对同一口径；对标公开计数不可推断转粉、曝光或成交。"}


GROWTH = "follows_per_1000_unique_viewers"
SCOPE = ("platform", "account", "start", "end", "cohort")
PLATFORMS = {"douyin", "kuaishou", "xiaohongshu", "x", "facebook", "tiktok"}


def target_scope(target):
    if target is None:
        return None
    if set(target) != set(SCOPE) or target["platform"] not in PLATFORMS or target["cohort"] not in {"organic", "paid"}:
        raise ValueError("目标字段、平台或流量口径无效")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", target["account"]):
        raise ValueError("目标账号须是项目代号")
    start, end = (target[k] for k in ("start", "end"))
    for stamp in (start, end):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp):
            raise ValueError("目标窗口须使用 UTC 秒精度 ISO 时间")
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if start >= end:
        raise ValueError("目标窗口起止无效")
    return dict(target)


def select_baseline(analysis, rows, target):
    if analysis["isolated"]:
        return None, "isolated_evidence"
    evidence = analysis["baselines"]
    if target:
        matches = [x for x in evidence if x["metric"] == GROWTH
                   and not x.get("content_id") and all(x[k] == target[k] for k in SCOPE)]
    else:
        # Count candidate scopes before checking for complete numerator/denominator:
        # a second account with missing evidence must not silently lose to the first.
        scopes = {tuple(x[k] for k in SCOPE) for x in rows
                  if x["role"] == "owned"}
        if len(scopes) > 1:
            return None, "target_required"
        growth = [x for x in evidence if x["metric"] == GROWTH and not x.get("content_id")]
        matches = growth or [x for x in evidence if x["metric"] != GROWTH]
    if len(matches) != 1:
        return None, "ambiguous_baseline" if matches else "missing_baseline"
    return matches[0], None


def save(root: Path, kind: str, source: dict, body: dict, summary: str) -> dict:
    data = {**{k: source[k] for k in ("schema", "project", "revision")}, "kind": kind, "data": body}
    raw = (f"# {kind}\n\n{summary}\n\n" + FENCE + "json\n" +
           json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" + FENCE + "\n").encode()
    name = kind + ".md"
    path = root / name
    if path.exists():
        if raw_read(path) != raw:
            raise ValueError("已有同修订文件内容不匹配")
    else:
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            tmp = Path(f.name)
            f.write(raw)
        try:
            try:
                os.link(tmp, path)
            except FileExistsError:
                if raw_read(path) != raw:
                    raise ValueError("并发产物冲突")
        finally:
            tmp.unlink(missing_ok=True)
    if raw_read(path) != raw:
        raise ValueError("产物回读失败")
    return ref(name, raw)


def run(transfer: Path, out: Path, *, target=None) -> dict:
    target = target_scope(target)
    snapshot, snap_ref = receive(transfer)
    if target and snapshot["data"].get("privacy") == "project_aliases_v1" and not re.fullmatch(r"acct-[0-9a-f]{40}", target["account"]):
        raise ValueError("实采目标账号须为采集仓生成的项目代号")
    analysis = analyze(snapshot["data"])
    scope_digest = hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()
    root = out / snapshot["project"] / snapshot["revision"] / ("v009-" + scope_digest)
    root.mkdir(parents=True, exist_ok=True)
    mode = snapshot["data"]["mode"]
    a = save(root, "analysis", snapshot, {**analysis, "snapshot": snap_ref, "mode": mode},
             f'模式：{mode}。收到 {analysis["coverage"]} 条，缺失 {analysis["missing"]} 条。{analysis["limits"]}')
    claimed = envelope(raw_read(root / a["file"]), "analysis")
    if claimed["data"]["snapshot"] != snap_ref or ref(a["file"], raw_read(root / a["file"])) != a:
        raise ValueError("分析回执不匹配")
    choice, hold = select_baseline(claimed["data"], snapshot["data"]["records"], target)
    ready = choice is not None
    status = "brief_ready_for_review" if ready else "awaiting_evidence"
    hypothesis = "下个等长同口径窗口只调整开场，单独验证表现变化。"
    f = save(root, "feedback", snapshot,
             {"analysis": a, "status": status, "mode": mode, "target": target, "hold_reason": hold,
              "proposal": hypothesis if ready else "核对目标账号与窗口，补齐唯一可比证据后重跑",
              "evidence": choice if ready else None},
             hypothesis if ready else "缺证或存在冲突，不输出创作建议。")
    brief = draft = None
    if ready:
        received = raw_read(root / f["file"])
        if ref(f["file"], received) != f:
            raise ValueError("方案回执不匹配")
        feedback = envelope(received, "feedback")["data"]
        x = feedback["evidence"]
        brief = save(root, "creative-brief", snapshot,
                     {"feedback": f, "mode": mode, "status": status, "owner": "内容负责人",
                      "objective": feedback["proposal"], "target": feedback["target"], "baseline": x, "validation_metric": x["metric"],
                      "controls": "保持题材、长度与流量口径尽量一致；不同窗口不可归因；不自动发布。"},
                     f'创意 Brief，待人审。仅调整前 3 秒开场；复测 {x["metric"]}（基线 {x["value"]}）。不自动发布。')
        raw_brief = raw_read(root / brief["file"])
        if ref(brief["file"], raw_brief) != brief:
            raise ValueError("创意 Brief 回执不匹配")
        envelope(raw_brief, "creative-brief")
        shots = [
            {"seconds": "0–3", "copy": "同一件东西，换个角度你会先注意哪里？"},
            {"seconds": "3–15", "copy": "先看正面，再转到侧面；主体和光线不变。"},
            {"seconds": "15–20", "copy": "再回看两种角度，你最先注意到的是哪一处？"},
        ]
        draft = save(root, "creative-draft", snapshot, {"brief": brief, "mode": mode, "shots": shots,
                     "status": "draft_for_review", "publish": False},
                     "下一条内容的开场测试稿；按实际选题替换主体，不编造事实。\n\n" +
                     "\n".join(f'- {shot["seconds"]} 秒：{shot["copy"]}' for shot in shots))
    return {"project": snapshot["project"], "revision": snapshot["revision"], "mode": mode,
            "status": status, "analysis": a, "feedback": f, "brief": brief, "draft": draft, "directory": str(root)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--transfer", required=True, type=Path, help="采集仓输出 02-transfer.md；快照同目录")
    cli.add_argument("--out", required=True, type=Path)
    for field in SCOPE:
        cli.add_argument("--target-" + field, help="涨粉目标字段；五项须同时提供")
    args = cli.parse_args()
    target = {k: getattr(args, "target_" + k) for k in SCOPE}
    if any(v is not None for v in target.values()) and not all(target.values()):
        cli.error("涨粉目标需同时提供平台、账号代号、UTC 开始、UTC 结束和流量口径")
    try:
        result = run(args.transfer, args.out, target=target if any(target.values()) else None)
    except (ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
        cli.exit(2, f"拒绝接收，未生成可用创作方案（{type(exc).__name__}）。\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
