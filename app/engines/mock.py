"""离线确定性引擎：无任何密钥与网络依赖，用于本地验证、演示与兜底降级。"""
from __future__ import annotations

import json

from app.engines.base import BaseEngine, EngineResult


class MockEngine(BaseEngine):
    name = "mock"

    def generate_json(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> EngineResult:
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
        return EngineResult(data=data, raw=raw, engine=self.name, model="mock-deterministic-v1")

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
        joined = f"{title} {claim}"
        for kw in ("医疗", "金融", "法律", "教育", "时政", "未成年"):
            if kw in joined:
                risk_level = "high"
                risk_reason = f"命中高风险关键字：{kw}"
                break
        if risk_level == "low" and high_risk_terms:
            for term in high_risk_terms:
                for token in str(term).split("/"):
                    t = token.strip()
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
        topic_title = ctx.get("topic", {}).get("title", "核心选题")
        hook = brief.get("hook") or f"别再盲目试错了，今天讲透：{topic_title}"
        single_point = brief.get("single_point") or topic_title
        support = brief.get("support") or ["一线实测案例", "结构化拆解步骤"]
        cta = brief.get("cta") or "评论区告诉我你卡在哪一步"
        must_exclude = brief.get("must_exclude") or []

        support_lines = "\n".join(f"- 论据 {idx}：{item}" for idx, item in enumerate(support, 1))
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
            f"| 12-35s | 步骤拆解屏幕/实物 | {support_lines.replace(chr(10), '；')} | 每句一个信息点 |\n"
            f"| 35-45s | 总结卡片 + 引导动作 | {cta} | 清晰单点 CTA |\n"
        )
        return {
            "title_a": hook,
            "title_b": f"{single_point}：普通人也能直接落地的 3 步闭环",
            "cover_text": "先跑通再扩张",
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
        rule_hits = ctx.get("rule_hits", [])
        has_cta = "CTA" in script_md or "评论" in script_md or "关注" in script_md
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
            "fact_check_note": "本地演示/离线模式未执行联网查证，高风险事实请人工核验来源",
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
