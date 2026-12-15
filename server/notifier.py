from __future__ import annotations

import logging
from typing import Dict, List, Mapping, Sequence, Tuple

import requests

from pipeline.src.screener import DEFAULT_DROP_THRESHOLD_PCT

from .config import ServerConfig

logger = logging.getLogger(__name__)
MAX_PUSH_ITEMS = 100


def format_threshold_pct(threshold_pct: float) -> str:
    val = round(abs(float(threshold_pct)), 2)
    return f"{val:g}"


def tonghuashun_stock_url(code: str) -> str:
    """Tonghuashun official mobile quote/F10 page (clickable directly in personal WeChat)."""
    return f"https://m.10jqka.com.cn/stockpage/hs_{code}/"


def _select_push_stocks(
    stocks: Sequence[Mapping[str, object]],
    limit: int = MAX_PUSH_ITEMS,
) -> Tuple[List[Mapping[str, object]], int]:
    """Keep all items normally; on extreme crash days (>100), prioritize streaks then deepest drops."""
    if len(stocks) <= limit:
        return list(stocks), 0
    prioritized = sorted(
        stocks,
        key=lambda s: (
            0 if int(s.get("consecutiveDropDays", 1)) >= 2 else 1,
            float(s["pctChg"]),
            str(s["code"]),
        ),
    )
    return prioritized[:limit], len(stocks) - limit


def render_wecom_text_chunks(
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
    review_page_url: str = "",
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
    session_label: str = "",
    summary_note: str = "",
    max_bytes: int = 1850,
) -> List[str]:
    """
    Render WeCom self-built app `text` message(s) compatible with personal WeChat plugin (微工作台).
    Shows strictly: stock name (clickable -> Tonghuashun), pctChg, and the 2 tags + 4-quarter dots.
    Automatically splits messages under WeCom's 2048-byte UTF-8 text limit.
    """
    thr = format_threshold_pct(drop_threshold_pct)
    total = len(stocks)
    streak_cnt = sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2)
    one_line_cnt = sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False)))
    shown_stocks, omitted_count = _select_push_stocks(stocks)

    label_suffix = f" {session_label}" if session_label else ""
    has_financials = any(bool(s.get("quarterDots")) for s in shown_stocks)
    legend_line = "\n近4季单季净利(新→旧)：🟢盈增 🟡盈降 🔴亏损" if has_financials else ""
    if summary_note:
        count_line = f"精选 {total} 只（连跌 {streak_cnt} · 一字跌停 {one_line_cnt}）\n条件：{summary_note}"
    else:
        count_line = f"主板跌幅>{thr}% 共 {total} 只（连跌 {streak_cnt} · 一字跌停 {one_line_cnt}）"
    header = f"【超跌主板 {trade_date}{label_suffix}】\n{count_line}{legend_line}"
    footer_lines: List[str] = []
    if omitted_count > 0:
        footer_lines.append(f"…其余 {omitted_count} 只请点击下方复盘网页查看")
    if review_page_url:
        footer_lines.append(f'<a href="{review_page_url}">查看近1年历史复盘</a>')
    footer = "\n".join(footer_lines)

    if total == 0:
        if summary_note:
            empty_msg = "当前盘中无符合尾盘精选条件的 A 股主板个股"
        else:
            empty_prefix = "当前盘中" if session_label in ("尾盘实时", "尾盘精选") else "今日收盘"
            empty_msg = f"{empty_prefix}无跌幅大于 {thr}% 的 A 股主板个股"
        body = f"{header}\n\n{empty_msg}"
        return [f"{body}\n\n{footer}".strip()] if footer else [body]

    stock_lines: List[str] = []
    for item in shown_stocks:
        code = str(item["code"])
        name = str(item["name"])
        pct = float(item["pctChg"])
        streak = int(item.get("consecutiveDropDays", 1))
        one_line = bool(item.get("isOneLineLimitDown", False))
        url = tonghuashun_stock_url(code)

        tags: List[str] = []
        if streak >= 2:
            tags.append(f"[连续{streak}天]")
        if one_line:
            tags.append("[一字跌停]")
        dots = str(item.get("quarterDots") or "").strip()
        if dots:
            tags.append(dots)
        tag_suffix = f" {' '.join(tags)}" if tags else ""
        stock_lines.append(f'<a href="{url}">{name}</a> {pct:.2f}%{tag_suffix}')

    raw_chunks: List[List[str]] = []
    current: List[str] = []
    reserve = len(header.encode("utf-8")) + len(footer.encode("utf-8")) + 64
    budget = max(400, max_bytes - reserve)

    cur_bytes = 0
    for line in stock_lines:
        line_bytes = len((line + "\n").encode("utf-8"))
        if current and cur_bytes + line_bytes > budget:
            raw_chunks.append(current)
            current = [line]
            cur_bytes = line_bytes
        else:
            current.append(line)
            cur_bytes += line_bytes
    if current:
        raw_chunks.append(current)

    total_parts = len(raw_chunks)
    messages: List[str] = []
    for idx, lines in enumerate(raw_chunks, start=1):
        prefix = header if idx == 1 else f"【超跌主板 {trade_date}{label_suffix} ({idx}/{total_parts})】"
        if total_parts > 1 and idx == 1:
            prefix = (
                f"【超跌主板 {trade_date}{label_suffix} (1/{total_parts})】\n"
                f"{count_line}"
                f"{legend_line}"
            )
        parts = [prefix, "", "\n".join(lines)]
        if idx == total_parts and footer:
            parts.extend(["", footer])
        messages.append("\n".join(parts))

    return messages


def send_wecom_app(
    corp_id: str,
    agent_id: str,
    secret: str,
    to_user: str,
    messages: Sequence[str],
    timeout: float = 15.0,
) -> List[Dict[str, object]]:
    """Send text message(s) via Tencent WeCom self-built app API (visible in personal WeChat)."""
    token_resp = requests.get(
        "https://qyapi.weixin.qq.com/cgi-bin/gettoken",
        params={"corpid": corp_id, "corpsecret": secret},
        timeout=timeout,
    )
    token_resp.raise_for_status()
    token_data = token_resp.json()
    if token_data.get("errcode") != 0 or not token_data.get("access_token"):
        raise RuntimeError(f"WeCom gettoken failed: {token_data}")
    access_token = str(token_data["access_token"])

    results: List[Dict[str, object]] = []
    send_url = "https://qyapi.weixin.qq.com/cgi-bin/message/send"
    for text in messages:
        resp = requests.post(
            send_url,
            params={"access_token": access_token},
            json={
                "touser": to_user or "@all",
                "msgtype": "text",
                "agentid": int(agent_id),
                "text": {"content": text},
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("errcode") != 0:
            hint = (
                "（请确认已将服务器公网 IP 加入企业微信应用「企业可信IP」）"
                if data.get("errcode") == 60020
                else ""
            )
            raise RuntimeError(f"WeCom message/send failed{hint}: {data}")
        results.append(data)
    return results


def send_wechat_notifications(
    config: ServerConfig,
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
    session_label: str = "",
    summary_note: str = "",
) -> List[str]:
    """Send formatted screening report via WeCom self-built app."""
    if not (config.wecom_corp_id and config.wecom_agent_id and config.wecom_secret):
        logger.warning("WeCom app credentials are not configured; skipping push.")
        return []

    messages = render_wecom_text_chunks(
        trade_date,
        stocks,
        review_page_url=config.review_page_url,
        drop_threshold_pct=config.drop_threshold_pct,
        session_label=session_label,
        summary_note=summary_note,
    )
    send_wecom_app(
        corp_id=config.wecom_corp_id,
        agent_id=config.wecom_agent_id,
        secret=config.wecom_secret,
        to_user=config.wecom_to_user,
        messages=messages,
    )
    logger.info("WeChat push sent via WeCom App (%d chunk(s)) for %s", len(messages), trade_date)
    return ["wecom_app"]
