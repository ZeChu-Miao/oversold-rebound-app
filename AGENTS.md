# AGENTS.md — 超跌主板运维与开发协作规范

## 1. 项目定位与策略硬规则

- **市场范围**：仅 A 股主板（沪市 `600/601/603/605`、深市 `000/001/002/003`），**直接排除 `ST` / `*ST` / `S*ST` / `SST`**，不做高价股自动过滤，不做基本面自动过滤（用户点击股票链接到同花顺手机页手动核查）。
- **核心筛选与动态查看**：
  - 微信推送默认阈值严格为 `跌幅 > 7%`（由 `.env` 中 `DROP_THRESHOLD_PCT=7.0` 控制）。
  - 底层按 `STORAGE_MIN_DROP_PCT=5.0` 存储，复盘网页支持临时切换 `5% ~ 20%` 查看并按临时阈值实时重算连跌天数，**网页端切换绝不能修改服务端推送默认阈值**。
- **盘面标签（严格仅 2 类，禁止擅自增加其他技术标签）**：
  1. **连续大跌天数**（`连续2天`、`连续3天`…）：严格按连续交易日每日超阈值累计，不统计间隔大跌。
  2. **一字跌停**：当日 `open == high == low == close` 且 `close <= round_half_up(pre_close * 0.90, 2)`。
- **业绩展示（仅辅助展示，不做自动过滤）**：
  - 仅展示最近 4 个**单季度**的**归母净利润与单季同比**（不看 PE、不看营收），客观 3 色状态：`🟢 盈增`（净利>0 且同比>0）、`🟡 盈降`（净利>0 且同比≤0）、`🔴 亏损`（净利≤0）。
  - 严格按 `公告日(noticeDate) <= 复盘日期` 匹配历史复盘财报，防止未来函数；数据由东方财富数据中心 `RPT_LICO_FN_CPD` 批量拉取并存于 `data/financials.json`（每天 18:30 静默增量更新最近 2 期）。
- **风险/澄清公告避雷提示（用于复盘网页展示与 14:30 尾盘精选过滤；15:05 收盘全量推送不加风险标）**：
  - 严格按 `公告日 <= 复盘日期` 回溯近 14 天东方财富法定公告 + 新浪互动易/董秘问答（`pipeline/src/risk_notices.py`，缓存于 `data/risk_notices_cache.json`）：第一层扫标题/分类识别硬雷（退市风险/立案违规/重组终止/停牌核查/独立澄清/减持利空），第二层按 5 套通用语义骨架扫《异常波动/风险提示/股价异动》正文及近 14 天互动易/董秘问答提取概念澄清原话。
- **每日定时节奏（`Asia/Shanghai`，仅工作日触发，自动跳过法定节假日）**：
  - `14:30`：`slot=intraday`，推送「尾盘精选」榜单（`跌幅 > 7%` + 最新单季盈增 `🟢` + 无近 14 天风险/澄清公告，不排除一字跌停；0 只也发简短通知）。
  - `15:05`：`slot=close`，默认静默拉取收盘终版数据落盘，**不发微信推送**（由 `ENABLE_CLOSE_PUSH=false` 控制，复盘网页可查看全量榜单）。
  - `18:30`：静默复核当日收盘数据并增量刷新近 2 期财报，不发微信。

## 2. 标准排查、修复与自动部署闭环

在本仓库处理线上异常或功能改动时，按以下闭环一次性执行到位（仓库所有者已授权自动测试、提交推送与远程部署）：

1. **先查真实证据再下结论**：遇到线上推送/数据异常，先 SSH 登录服务器查看容器状态、有效日志和 `./data` 实际落盘数据。
2. **修复并补测试**：修改代码后同步补充或更新单元测试，运行全量测试确保全部通过：
   ```bash
   .venv/bin/python -m unittest discover -s pipeline/tests -v
   .venv/bin/python -m unittest discover -s server/tests -v
   ```
3. **提交、推送并一键部署上线**：
   - 测试通过后直接 `git commit && git push origin master`。
   - 执行 `./scripts/remote-deploy.sh ubuntu@123.206.213.35` 自动同步构建并重启容器。
   - 部署完成后核验 `http://123.206.213.35:8080/health` 及容器启动日志中的定时任务注册信息。
4. **安全与防打扰红线**：
   - 严禁将 `.env`、`data/.push_state.json` 或任何企业微信 Secret / Token 提交到 Git。
   - 企业微信推送对象为 `@all`（含其他成员），**未经用户明确要求，不要主动执行 `--force` 重复群发正式推送**。

## 3. 常用线上运维命令

- **查看容器状态与有效日志（过滤健康检查噪音）**：
  ```bash
  ssh ubuntu@123.206.213.35 "cd ~/oversold-rebound-app && sudo docker compose ps && sudo docker compose logs --tail=200 | grep -v 'GET /health'"
  ```
- **一键发布最新代码**：
  ```bash
  ./scripts/remote-deploy.sh ubuntu@123.206.213.35
  ```
- **手动补发今日推送（需用户确认）**：
  ```bash
  ssh ubuntu@123.206.213.35 "cd ~/oversold-rebound-app && sudo docker compose exec -T screener python -m server.cli push-today --force --slot close"
  ```

## 4. 关键技术约束与历史踩坑备忘

- **交易日校验必须用实时指数接口**：优先腾讯 `qt.gtimg.cn/q=sh000001` → 备用新浪 `hq.sinajs.cn/list=sh000001`。不要用日 K 线接口判断当天是否开市（日 K 线在 15:30 后才更新，会导致 14:30/15:05 误判休市）。
- **严禁实时快照覆盖历史交易日**：`server/jobs.py` 已内置 `actual_date < today_iso and actual_date in existing_days` 保护，避免非开盘时段手动点「刷新」污染上一交易日数据进而导致次日连跌标签错乱。
- **行情源选择**：腾讯云机房优先使用新浪 `Market_Center.getHQNodeData` 快照（东财易断连，作备用）；修复历史单日数据时可用腾讯不复权日 K 线 `web.ifzq.gtimg.cn/appstock/app/kline/kline?param=<sym>,day,,,5`；使用 `baostock` 时必须保持低并发（`BAOSTOCK_WORKERS=2`）并使用 `spawn` 进程上下文。
