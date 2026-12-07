"""离线确定性工具：无密钥与网络依赖，用于本地验证、演示与最终兜底。"""
from __future__ import annotations

import json

from app.tools.base import BaseHubTool, ToolResult


class MockTool(BaseHubTool):
    name = "mock"

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        ctx = context or {}
        if step == "score":
            data = self._score(ctx)
        elif step == "write":
            data = self._write(ctx)
        elif step == "qc":
            data = self._qc(ctx)
        elif step in {"report", "analyze"}:
            data = self._report(ctx)
        elif step == "learn":
            data = self._learn(ctx)
        else:
            data = {"ok": True, "step": step, "note": "mock handled"}
        raw = json.dumps(data, ensure_ascii=False)
        return ToolResult(data=data, raw=raw, tool=self.name, model="mock-deterministic-v2")

    def _score(self, ctx: dict) -> dict:
        topic = ctx.get("topic", {})
        title = str(topic.get("title", ""))
        claim = str(topic.get("claim", ""))
        pillar = str(topic.get("pillar", ""))
        source_note = str(topic.get("source_note", ""))
        high_risk_terms = ctx.get("require_human_review", [])

        scores = {
            "relevance": 4.5 if pillar else 3.5,
            "heat": 4.2 if ("提问" in source_note or "评论" in source_note or "高频" in source_note) else 3.8,
            "differentiation": 4.0 if claim else 3.2,
            "executability": 4.3,
            "timeliness": 3.8,
        }
        risk_level = "low"
        risk_reason = "无高风险敏感要素"
        joined = f"{title} {claim}".lower()
        for kw in ("医疗", "金融", "法律", "教育", "时政", "未成年", "financial", "medical", "legal", "crypto", "minor"):
            if kw in joined:
                risk_level = "high"
                risk_reason = f"命中高风险关键字：{kw}"
                break
        if risk_level == "low" and high_risk_terms:
            for term in high_risk_terms:
                for token in str(term).split("/"):
                    t = token.strip().lower()
                    if t and t in joined:
                        risk_level = "high"
                        risk_reason = f"命中人工复核类目：{t}"
                        break
        return {
            "scores": scores,
            "risk_level": risk_level,
            "risk_reason": risk_reason,
            "rationale": f"基于支柱「{pillar or '未指定'}」与来源「{source_note or '无'}」完成五维评分",
        }

    def _write(self, ctx: dict) -> dict:
        brief = ctx.get("brief", {})
        platform = ctx.get("platform", "douyin")
        spec = ctx.get("platform_spec", {})
        fmt = ctx.get("format") or spec.get("format") or "video"
        lang = spec.get("language") or ("en" if platform in {"x", "tiktok", "facebook"} else "zh")
        topic_title = ctx.get("topic", {}).get("title", "核心选题")
        hook = brief.get("hook") or (f"Stop guessing: {topic_title}" if lang == "en" else f"别再盲目试错了，今天讲透：{topic_title}")
        single_point = brief.get("single_point") or topic_title
        support = brief.get("support") or (["Verified data loop", "Risk guardrails"] if lang == "en" else ["一线实测案例", "结构化拆解步骤"])
        cta = brief.get("cta") or ("Follow and comment 'guide' below" if lang == "en" else "评论区告诉我你卡在哪一步")

        if platform == "x" or (fmt == "post" and int(spec.get("max_script_chars") or 9999) <= 280):
            bullet_str = " | ".join(str(x) for x in support[:2])
            post_body = f"{hook}\n\n{single_point} — {bullet_str}.\n\n{cta}"
            max_chars = int(spec.get("max_script_chars") or 280)
            if len(post_body) > max_chars:
                post_body = post_body[: max_chars - 3].rstrip() + "..."
            return {
                "title_a": hook[:80],
                "title_b": single_point[:80],
                "cover_text": "",
                "script_md": post_body,
                "estimated_seconds": 0,
                "self_check": {"starts_without_fluff": True, "single_point_focused": True, "has_clear_cta": True},
            }

        if fmt == "post":
            bullets = "\n".join(f"- {item}" for item in support[:3])
            script_md = (
                f"# {hook}\n\n"
                f"**Core Takeaway**: {single_point}\n\n"
                f"{bullets}\n\n"
                f"{cta}\n"
            )
            return {
                "title_a": hook[:80],
                "title_b": single_point[:80],
                "cover_text": hook[:20],
                "script_md": script_md,
                "estimated_seconds": 0,
                "self_check": {"starts_without_fluff": True, "single_point_focused": True, "has_clear_cta": True},
            }

        if fmt == "image_text":
            slides = [
                f"图1｜封面：{hook[:12]}",
                f"图2｜痛点：{brief.get('audience', '目标人群真实处境')}",
                f"图3｜主张：{single_point}",
                f"图4｜论据：{support[0] if support else '实测数据'}",
                f"图5｜方法：{support[1] if len(support) > 1 else '可执行步骤'}",
                f"图6｜行动：{cta}",
            ]
            slides_md = "\n".join(f"- {s}" for s in slides)
            title_a = hook[: int(spec.get("max_title_chars") or 20)]
            script_md = (
                f"# {topic_title}\n\n"
                f"【标题A】{title_a}\n"
                f"【标题B】{single_point[:20]}\n"
                f"【首图文案】{single_point[:12]}\n\n"
                f"## 图集结构（6 图）\n{slides_md}\n\n"
                f"## 正文\n{hook}\n\n{single_point}。\n\n{cta}\n"
            )
            return {
                "title_a": title_a,
                "title_b": single_point[:20],
                "cover_text": single_point[:12],
                "script_md": script_md,
                "estimated_seconds": 0,
                "self_check": {"starts_without_fluff": True, "single_point_focused": True, "has_clear_cta": True},
            }

        support_lines = "；".join(f"论据 {idx}：{item}" for idx, item in enumerate(support, 1))
        if lang == "en":
            support_en = "; ".join(f"Point {idx}: {item}" for idx, item in enumerate(support, 1))
            script_md = (
                f"# {topic_title}\n\n"
                f"【标题A】{hook}\n"
                f"【标题B】{single_point}: 3-step loop\n"
                f"【封面文案】Ship the loop first\n"
                f"【平台】{platform} ｜ 【目标时长】45s\n\n"
                f"| Timeline | Visual | Script / Captions | Notes |\n"
                f"|---|---|---|---|\n"
                f"| 0-3s | Direct face close-up | {hook} | Open with the hook |\n"
                f"| 3-15s | Before/after split | {single_point} | Clear promise |\n"
                f"| 15-35s | Workflow walkthrough | {support_en} | One point per line |\n"
                f"| 35-45s | Summary card | {cta} | Single clear CTA |\n"
            )
        else:
            script_md = (
                f"# {topic_title}\n\n"
                f"【标题A】{hook}\n"
                f"【标题B】{single_point}：普通人也能直接落地的 3 步闭环\n"
                f"【封面文案】先跑通再扩张\n"
                f"【平台】{platform} ｜ 【目标时长】45s\n\n"
                f"| 时间轴 | 画面 | 台词/字幕 | 备注 |\n"
                f"|---|---|---|---|\n"
                f"| 0-3s | 人物正对镜头特写 | {hook} | 钩子直接抛痛点 |\n"
                f"| 3-12s | 对比演示图 | {single_point}，今天用真实数据拆给你看 | 给出清晰承诺 |\n"
                f"| 12-35s | 步骤拆解屏幕/实物 | {support_lines} | 每句一个信息点 |\n"
                f"| 35-45s | 总结卡片 + 引导动作 | {cta} | 清晰单点 CTA |\n"
            )
        return {
            "title_a": hook,
            "title_b": f"{single_point}：普通人也能直接落地的 3 步闭环" if lang != "en" else f"{single_point}: 3-step loop",
            "cover_text": "先跑通再扩张" if lang != "en" else "Ship the loop",
            "script_md": script_md,
            "estimated_seconds": 45,
            "self_check": {
                "starts_without_fluff": True,
                "single_point_focused": True,
                "has_clear_cta": True,
            },
        }

    def _qc(self, ctx: dict) -> dict:
        script_md = str(ctx.get("script_md", ""))
        lower = script_md.lower()
        rule_hits = ctx.get("rule_hits", [])
        cta_markers = (
            "cta", "评论", "关注", "私信",
            "follow", "comment", "reply", "subscribe", "link", "dm", "share", "save", "bookmark",
        )
        has_cta = any(m in lower for m in cta_markers)
        passed = (len(rule_hits) == 0) and bool(script_md.strip()) and has_cta
        issues = list(rule_hits)
        if not script_md.strip():
            issues.append("脚本正文为空")
        if not has_cta:
            issues.append("缺少明确 CTA 引导")
        return {
            "passed": passed,
            "ai_taste_score": 2 if passed else 6,
            "issues": issues,
            "suggestions": [] if passed else ["清理命中禁用词并补全结尾单点 CTA"],
            "fact_check_note": "本地离线模式未执行联网查证，高风险事实请人工核验来源",
        }

    def _report(self, ctx: dict) -> dict:
        summary = ctx.get("summary", {})
        total_imp = summary.get("impressions", 0)
        avg_ctr = summary.get("avg_ctr", 0.0)
        return {
            "diagnosis": (
                f"本期累计曝光 {total_imp}，平均点击率 {avg_ctr:.1%}；"
                "建议保留高完播强钩子结构，并继续追踪高意向评论。"
            ),
            "writeback_actions": [
                "将高互动选题的钩子句式沉淀入爆款结构库",
                "对点击率低于中位数的内容单独测试封面与前 3 秒变体",
            ],
        }

    def _learn(self, ctx: dict) -> dict:
        summary = ctx.get("summary", {})
        proposals = [
            {
                "scope": "prompts/writer_v1.md",
                "proposal": "在脚本开头增加「真实预算/具体场景锚点」约束，避免泛化空洞开场",
                "evidence": f"基于近期 {summary.get('contents_count', 0)} 条内容与表现汇总",
            },
            {
                "scope": "rules/scoring_weights.json",
                "proposal": "保持相关性 0.30 与热度 0.25 权重，新增对评论区高意向提问信号的加权关注",
                "evidence": "高频提问来源内容在完播与互动上表现更稳",
            },
        ]
        return {"proposals": proposals}
