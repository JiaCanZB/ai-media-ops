# v0.0.9 跨仓离线验收

- 验收输入：合成数据。采集仓候选为 `b3f03cc845d462a28c47f6a14a146a12094d191c`，框架仓候选为 `a36a3288b20fedad55578b0616132597441e83b5`。
- 64 项运营仓单测、20 项采集仓单测。DeepSeek 1214 检查使用模拟 HTTP：默认不调用，显式推理、输出上限、计费与完整 JSON 校验；截断计费后正常降级，不回显原响应。
- 四个六平台样例/合成授权导入闭环：混合项目各 31 条、6 份 Markdown、待审不可发布；纯对标项目各 29 条、4 份 Markdown、缺证不出稿。篡改快照拒收，导入交接不含原始标识或链接。
- 五个定向场景：主号 8/400 → 每千 20，店铺 12/300（40）和旧窗口都不能替换；缺少目标或目标分子、流量不匹配时只有分析和反馈；真实零关注可形成零基线，不作缺失。
- 旧双平台链路仍验证 6 份 Markdown，明确选定抖音目标后产生待审草稿；不再依赖第一个自营账号。
- 没有真实账号数据、模型网络调用、Notion 写入或发布。不能把模拟请求当作线上模型或接口通过。

从运营仓运行 `python3 -m unittest discover -s tests` 和 `python3 scripts/verify_feedback_loop.py --collection-repo ../ai-media-data-feedback`。从采集仓运行 `python3 -m unittest discover -s tests` 和 `python3 scripts/verify_six_platform_loop.py --ops ../ai-media-ops --out /tmp/v009-fresh`（输出目录须为空）。
