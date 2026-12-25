# v0.0.10 跨仓离线复测

在干净、无 `.env`、无凭证的三仓候选版本上执行。只用合成输入和本地 HTTP 替身；不调用真实模型或平台 API、不发送 Webhook、不访问 Notion、也不发布内容。DeepSeek `deepseek-flash` 的线上质量及实际账单不在此次验证范围内。

## 复测覆盖

- 两个旧导入入口 JSON/CSV 均显式加 `--collect-only`，生成同一项目修订的匿名 Markdown 快照和回执，可以交给 Ops。
- 四个六平台闭环覆盖自营／对标混合和纯对标，分别走合成样例和授权导入入口。混合项目逐份回读六份文件，验证快照、回执、分析、方案、Brief 与待验收草稿的摘要引用，不给发布权限。纯对标只交分析和反馈。篡改快照会被拒收。
- 八个指定账号场景：目标正确、流量口径不符、目标不明、缺分子、真实零，以及不同源晚到单项、禁止跨源拼接和多条完整候选。旧版双平台项目仍可按精确范围获得未发布草稿。
- 付费路由在零额度、不足额度及已有占额时不发请求；计费用量已知的不可用响应仍记账并降级，未返回用量不冒充免费。日志与演练不向已配置的 Webhook 推送。

## 重跑方式

```bash
# 在 ai-media-ops 目录
python3 -m unittest discover -s tests -v
python3 scripts/verify_feedback_loop.py --collection-repo ../ai-media-data-feedback
# 在 ai-media-data-feedback 目录
python3 -m unittest discover -s tests -v
python3 scripts/verify_six_platform_loop.py --ops ../ai-media-ops --out /tmp/accept-v010
```

六平台验收要求新建或使用空输出目录。旧版本结果保留在 [v0.0.9 验收记录](acceptance-v009.md)。
