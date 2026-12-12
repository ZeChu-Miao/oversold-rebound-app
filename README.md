# 超跌主板 (Oversold Rebound Screener)

面向 A 股主板中短期「超跌反弹」策略的轻量 Android App 与盘后自动化数据管道。

## 策略规则

- **市场范围**：仅 A 股主板（沪市 `600/601/603/605`、深市 `000/001/002/003`），不做高价股自动过滤。
- **核心筛选条件**：目标交易日收盘跌幅 **严格大于 7%**（`pctChg < -7.0`）。
- **盘面标签（仅 2 类）**：
  1. **连续大跌天数**（`连续2天`、`连续3天`...）：严格按连续交易日每日跌幅 `> 7%` 累计计算，不统计间隔大跌。
  2. **一字跌停**：当日 `开盘价 == 最高价 == 最低价 == 收盘价` 且触及主板跌停价（`昨收 × 0.9` 四舍五入到分）。
- **基本面判断**：程序不做任何基本面自动过滤；点击个股可一键跳转东方财富 / 同花顺 / F10 网页，由本人手动核查基本面。
- **历史复盘**：支持快速切换并查看**最近 1 年**内任意历史交易日的筛选结果。

## 仓库结构

```text
oversold-rebound-app/
├── .github/workflows/daily-update.yml   # 每个交易日盘后自动拉取并发布近 1 年静态数据
├── pipeline/                            # Python 数据采集与策略计算管道（Baostock / Tushare）
│   ├── src/                             # 筛选逻辑、连跌统计、一字跌停判定、按月分片输出
│   └── tests/                           # 策略核心规则单元测试
├── data/                                # GitHub Pages 发布的静态 JSON 数据目录（manifest + 按月分片）
└── android/                             # Kotlin + Jetpack Compose 原生 Android App
```

## 快速上手

### 1. 开启盘后自动更新（GitHub Actions + GitHub Pages）

1. 将本仓库推送到 GitHub。
2. 在仓库 `Settings -> Pages` 中将发布源设置为 `GitHub Actions`（或部署 `data/` 目录）。
3. 首次运行可手动触发工作流 **Daily A-Share Main Board Screener**（勾选 `full_backfill = true` 生成近 1 年历史数据）。
4. 之后每个交易日北京时间 16:30 自动增量更新当天收盘结果。
5. （可选）如果你有 Tushare Token，可在仓库 `Settings -> Secrets -> Actions` 添加 `TUSHARE_TOKEN`，采集速度更快；不配置时默认使用免费的 `baostock`。

### 2. 编译并安装 Android App

1. 使用 Android Studio 打开 `android/` 目录，等待 Gradle Sync 完成。
2. 直接运行即可查看内置演示数据；点击右上角设置图标填入你的数据地址（例如 `https://<你的用户名>.github.io/<仓库名>/data/`），即可同步真实近 1 年行情并离线复盘。
