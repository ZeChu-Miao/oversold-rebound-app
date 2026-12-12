# 超跌主板 (Oversold Rebound Screener)

面向 A 股主板中短期「超跌反弹」策略的 **15:15 个人微信准点推送 + 微信内近 1 年历史复盘网页**服务（Docker Compose 一键部署）。

## 策略规则

- **市场范围**：仅 A 股主板（沪市 `600/601/603/605`、深市 `000/001/002/003`），排除 `ST` / `*ST` 股，不做高价股自动过滤。
- **核心筛选条件**：目标交易日收盘跌幅 **严格大于 7%**（`pctChg < -7.0`）。
- **盘面标签（仅 2 类）**：
  1. **连续大跌天数**（`连续2天`、`连续3天`…）：严格按连续交易日每日跌幅 `> 7%` 累计，不统计间隔大跌。
  2. **一字跌停**：当日 `开盘价 == 最高价 == 最低价 == 收盘价` 且触及主板跌停价（`昨收 × 0.9` 四舍五入到分）。
- **基本面手动核查**：程序不做基本面过滤；微信推送与复盘网页中点击任意股票名，直接跳**同花顺官方手机行情/F10 页**手动核查基本面。
- **近 1 年历史复盘**：推送底部附带「查看近 1 年历史复盘」链接，在微信内直接切换近 1 年任意交易日复盘。

## 项目结构

```text
oversold-rebound-app/
├── Dockerfile & docker-compose.yml       # 容器化一键部署
├── .env.example                          # 环境变量模板（真实密钥存 .env，不入库）
├── scripts/remote-deploy.sh              # 本机一键同步并部署到云服务器
├── .github/workflows/deploy-server.yml   # 可选：push 自动部署工作流
├── pipeline/src/
│   ├── screener.py                       # 主板筛选、去 ST、连跌天数、一字跌停核心算法
│   ├── snapshot_provider.py              # 15:15 东财/新浪双源极速收盘快照（自动跳过节假日）
│   ├── providers.py                      # 8 进程并发 Baostock（近 1 年回填 & 18:30 复核）
│   └── storage.py                        # 近 1 年滚动窗口按月分片存储
└── server/
    ├── config.py                         # 环境变量配置
    ├── wecom_crypto.py                   # 企业微信回调 URL 校验（免备案域名直接用 IP）
    ├── notifier.py                       # 企业微信自建应用推送（直达个人微信微工作台）
    ├── jobs.py                           # 15:15 推送 / 18:30 静默复核 / backfill
    ├── app.py                            # FastAPI 服务 + APScheduler 定时调度
    ├── cli.py                            # 命令行运维入口
    └── static/index.html                 # 微信内近 1 年历史复盘 H5 网页
```

## 快速部署与运维

```bash
# 1. 本机配置 .env 后，一键同步并启动云服务器容器
./scripts/remote-deploy.sh ubuntu@<你的服务器IP>

# 2. 在企业微信应用「接收消息 -> 设置 API 接收」点保存，再将服务器 IP 加入「企业可信IP」

# 3. 验收微信推送 + 一次性回填近 1 年历史（仅需跑 1 次，约 2~3 分钟）
ssh ubuntu@<你的服务器IP> 'cd ~/oversold-rebound-app && docker compose exec -T screener python -m server.cli test-push'
ssh ubuntu@<你的服务器IP> 'cd ~/oversold-rebound-app && docker compose exec -T screener python -m server.cli backfill'
```
