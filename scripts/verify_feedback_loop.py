"""Run one offline project through the collection and operations repositories."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run_cli(checkout, module, *args):
    completed = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-m", module, *map(str, args)],
        cwd=checkout,
        env={},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    if completed.returncode:
        raise ValueError(f"{module} 失败（退出码 {completed.returncode}）\n{completed.stderr.strip()}")
    return json.loads(completed.stdout)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_markdown(directory, kind, project, revision):
    path = directory / f"{kind}.md"
    raw = path.read_bytes()
    parts = raw.decode("utf-8").split("\n```json\n")
    check(len(parts) == 2 and parts[1].endswith("\n```\n"), f"{path.name} 的数据区无效")
    envelope = json.loads(parts[1].removesuffix("\n```\n"))
    check(
        (envelope["schema"], envelope["project"], envelope["revision"], envelope["kind"])
        == (1, project, revision, kind),
        f"{path.name} 的项目、修订或类型不一致",
    )
    return envelope["data"], {"file": path.name, "sha256": hashlib.sha256(raw).hexdigest()}


def verify(collection, ops, output):
    project = "feedback-acceptance"
    collected = run_cli(
        collection, "feedback.pipeline", "--project", project, "--capture-sample",
        "--collect-only", "--out", output / "collected",
    )
    revision = collected["revision"]
    collection_dir = Path(collected["directory"])
    snapshot, snapshot_ref = read_markdown(collection_dir, "01-snapshot", project, revision)
    transfer, transfer_ref = read_markdown(collection_dir, "02-transfer", project, revision)
    check(
        transfer["snapshot"] == snapshot_ref
        and collected["transfer"] == transfer_ref
        and transfer["status"] == "ready_for_ops",
        "采集交接回执不匹配",
    )
    check({row["platform"] for row in snapshot["records"]} == {"douyin", "tiktok"}, "缺少平台样本")
    check(
        {row["provenance"]["capture_route"] for row in snapshot["records"]}
        == {"official_authorized", "manual_public"},
        "缺少采集路线样本",
    )

    received = run_cli(
        ops, "app.hub.feedback_ingest", "--transfer", collection_dir / transfer_ref["file"],
        "--out", output / "received",
        "--target-platform", "douyin", "--target-account", "douyin-owned-fixture",
        "--target-start", "2026-12-11T00:00:00Z", "--target-end", "2026-12-12T00:00:00Z",
        "--target-cohort", "organic",
    )
    receive_dir = Path(received["directory"])
    parent = snapshot_ref
    for kind, field, previous in (
        ("analysis", "analysis", "snapshot"),
        ("feedback", "feedback", "analysis"),
        ("creative-brief", "brief", "feedback"),
        ("creative-draft", "draft", "brief"),
    ):
        payload, reference = read_markdown(receive_dir, kind, project, revision)
        check(payload[previous] == parent and received[field] == reference, f"{kind} 的摘要链不匹配")
        check(payload["mode"] == "sample", f"{kind} 缺少合成样本标记")
        if kind == "creative-brief":
            check(payload["baseline"]["account"] == "douyin-owned-fixture"
                  and payload["baseline"]["value"] == 10, "旧两平台项目未使用指定的抖音涨粉基线")
        parent = reference
    check(received["status"] == "brief_ready_for_review", "中枢未生成可验收方案")
    check(payload["status"] == "draft_for_review" and payload["publish"] is False, "草稿状态错误")
    return {"status": "passed", "mode": "sample", "project": project,
            "revision": revision, "markdown_verified": 6, "final": parent}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection-repo", required=True, type=Path)
    args = parser.parse_args()
    ops = Path(__file__).resolve().parents[1]
    collection = args.collection_repo.resolve()
    with tempfile.TemporaryDirectory(prefix="ai-media-feedback-") as directory:
        try:
            result = verify(collection, ops, Path(directory))
        except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            parser.exit(1, f"单项目闭环验收失败\n{exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
