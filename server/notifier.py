from __future__ import annotations

import html
import logging
from typing import Dict, List, Mapping, Sequence

import requests

from .config import ServerConfig

logger = logging.getLogger(__name__)
MAX_PUSH_ITEMS = 100


def _select_push_stocks(
    stocks: Sequence[Mapping[str, object]],
    limit: int = MAX_PUSH_ITEMS,
) -> tuple[List[Mapping[str, object]], int]:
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


def tonghuashun_stock_url(code: str) -> str:
    """
    Tonghuashun official mobile quote/F10 page.
    Works reliably inside WeChat's built-in browser and offers 1-tap open in Tonghuashun App.
    """
    return f"https://m.10jqka.com.cn/stockpage/hs_{code}/"


def build_push_title(trade_date: str, stocks: Sequence[Mapping[str, object]]) -> str:
    total = len(stocks)
    if total == 0:
        return f"超跌主板 {trade_date}｜今日无跌幅>7%主板股"
    streak_cnt = sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2)
    one_line_cnt = sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False)))
    return f"超跌主板 {trade_date}｜共 {total} 只（连跌 {streak_cnt} · 一字跌停 {one_line_cnt}）"


def render_wechat_html(
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
    review_page_url: str = "",
) -> str:
    """
    Render compact mobile HTML card for personal WeChat (PushPlus / WxPusher).
    Shows strictly: stock name (click -> Tonghuashun), pctChg, and the 2 tags only.
    """
    total = len(stocks)
    streak_cnt = sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2)
    one_line_cnt = sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False)))
    shown_stocks, omitted_count = _select_push_stocks(stocks)

    rows_html: List[str] = []
    if total == 0:
        rows_html.append(
            '<div style="padding:20px 0;text-align:center;color:#64748b;font-size:14px;">'
            "今日收盘无跌幅大于 7% 的 A 股主板个股"
            "</div>"
        )
    else:
        for item in shown_stocks:
            code = html.escape(str(item["code"]))
            name = html.escape(str(item["name"]))
            pct = float(item["pctChg"])
            streak = int(item.get("consecutiveDropDays", 1))
            one_line = bool(item.get("isOneLineLimitDown", False))
            url = tonghuashun_stock_url(code)

            tags_parts: List[str] = []
            if streak >= 2:
                tags_parts.append(
                    '<span style="display:inline-block;padding:1px 6px;margin-right:4px;'
                    "border-radius:4px;background:#fff3e0;color:#c25e00;font-size:11px;"
                    f'font-weight:600;">连续{streak}天</span>'
                )
            if one_line:
                tags_parts.append(
                    '<span style="display:inline-block;padding:1px 6px;border-radius:4px;'
                    'background:#ffebee;color:#c62828;font-size:11px;font-weight:600;">一字跌停</span>'
                )
            tags_html = "".join(tags_parts)

            rows_html.append(
                f"""
                <a href="{url}" style="display:flex;justify-content:space-between;align-items:center;
                   padding:10px 8px;border-bottom:1px solid #f1f5f9;text-decoration:none;color:inherit;">
                  <div>
                    <div style="font-size:15px;font-weight:600;color:#0f172a;">
                      {name}
                      <span style="font-size:12px;font-weight:400;color:#94a3b8;margin-left:4px;">{code}</span>
                    </div>
                    {f'<div style="margin-top:4px;">{tags_html}</div>' if tags_html else ''}
                  </div>
                  <div style="text-align:right;white-space:nowrap;">
                    <span style="font-size:16px;font-weight:700;color:#0e8a4e;">{pct:.2f}%</span>
                    <div style="font-size:11px;color:#64748b;margin-top:2px;">同花顺 &rsaquo;</div>
                  </div>
                </a>
                """.strip()
            )

    omitted_notice = ""
    if omitted_count > 0:
        omitted_notice = (
            '<div style="padding:10px 8px;text-align:center;color:#64748b;font-size:12px;">'
            f"今日极端行情共 {total} 只，此处优先展示前 {len(shown_stocks)} 只（含连跌标的），"
            f"其余 {omitted_count} 只请点击下方按钮查看完整榜单"
            "</div>"
        )

    review_footer = ""
    if review_page_url:
        escaped_url = html.escape(review_page_url)
        review_footer = (
            f'<div style="margin-top:14px;text-align:center;">'
            f'<a href="{escaped_url}" style="display:inline-block;padding:9px 18px;border-radius:8px;'
            f'background:#1e3a5f;color:#ffffff;font-size:13px;font-weight:600;text-decoration:none;">'
            f"查看近 1 年历史复盘</a></div>"
        )

    return f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Helvetica Neue',sans-serif;
         max-width:600px;margin:0 auto;background:#ffffff;color:#0f172a;">
      <div style="padding:12px 10px;background:#f8fafc;border-radius:8px;margin-bottom:8px;">
        <div style="font-size:16px;font-weight:700;">超跌主板 · {html.escape(trade_date)}</div>
        <div style="font-size:12px;color:#475569;margin-top:4px;">
          A股主板收盘跌幅 &gt; 7% · 共 <b>{total}</b> 只 · 连续大跌 <b>{streak_cnt}</b> 只 · 一字跌停 <b>{one_line_cnt}</b> 只
        </div>
        <div style="font-size:11px;color:#94a3b8;margin-top:2px;">
          点击股票名称直达同花顺查看行情与基本面
        </div>
      </div>
      <div>
        {"".join(rows_html)}
        {omitted_notice}
      </div>
      {review_footer}
    </div>
    """.strip()


def render_wechat_markdown(
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
    review_page_url: str = "",
) -> str:
    """Markdown format for Server酱 (sctapi.ftqq.com)."""
    total = len(stocks)
    streak_cnt = sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2)
    one_line_cnt = sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False)))

    lines = [
        f"### 超跌主板 · {trade_date}",
        f"A股主板收盘跌幅 > 7%：共 **{total}** 只（连续大跌 **{streak_cnt}** · 一字跌停 **{one_line_cnt}**）",
        "",
    ]
    if total == 0:
        lines.append("> 今日收盘无跌幅大于 7% 的 A 股主板个股。")
    else:
        lines.append("| 股票（点击跳同花顺） | 跌幅 | 盘面标签 |")
        lines.append("| --- | ---: | --- |")
        for item in stocks:
            code = str(item["code"])
            name = str(item["name"])
            pct = float(item["pctChg"])
            streak = int(item.get("consecutiveDropDays", 1))
            one_line = bool(item.get("isOneLineLimitDown", False))
            url = tonghuashun_stock_url(code)

            tags: List[str] = []
            if streak >= 2:
                tags.append(f"`连续{streak}天`")
            if one_line:
                tags.append("`一字跌停`")
            tag_str = " ".join(tags) if tags else "-"
            lines.append(f"| [{name} ({code})]({url}) | **{pct:.2f}%** | {tag_str} |")

    if review_page_url:
        lines.extend(["", f"[打开近 1 年历史复盘页面]({review_page_url})"])
    return "\n".join(lines)


def render_wecom_text_chunks(
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
    review_page_url: str = "",
    max_bytes: int = 1850,
) -> List[str]:
    """
    Render WeCom self-built app `text` message(s) compatible with personal WeChat plugin (微工作台).
    Uses native `<a href="...">` clickable links to Tonghuashun and automatically splits messages
    under WeCom's 2048-byte UTF-8 text limit.
    """
    total = len(stocks)
    streak_cnt = sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2)
    one_line_cnt = sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False)))
    shown_stocks, omitted_count = _select_push_stocks(stocks)

    header = (
        f"【超跌主板 {trade_date}】\n"
        f"主板跌幅>7% 共 {total} 只（连跌 {streak_cnt} · 一字跌停 {one_line_cnt}）"
    )
    footer_lines: List[str] = []
    if omitted_count > 0:
        footer_lines.append(f"…其余 {omitted_count} 只请点击下方复盘网页查看")
    if review_page_url:
        footer_lines.append(f'<a href="{review_page_url}">查看近1年历史复盘</a>')
    footer = "\n".join(footer_lines)

    if total == 0:
        body = f"{header}\n\n今日收盘无跌幅大于 7% 的 A 股主板个股"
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
        tag_suffix = f" {' '.join(tags)}" if tags else ""
        stock_lines.append(f'<a href="{url}">{name}</a> {pct:.2f}%{tag_suffix}')

    raw_chunks: List[List[str]] = []
    current: List[str] = []
    # Reserve space for header/continuation prefix and potential footer.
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
        prefix = header if idx == 1 else f"【超跌主板 {trade_date} ({idx}/{total_parts})】"
        if total_parts > 1 and idx == 1:
            prefix = f"【超跌主板 {trade_date} (1/{total_parts})】\n主板跌幅>7% 共 {total} 只（连跌 {streak_cnt} · 一字跌停 {one_line_cnt}）"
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
    """Send text message(s) via Tencent WeCom self-built app API (visible in personal WeChat via 微工作台)."""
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
            hint = "（请确认已将服务器公网 IP 加入企业微信应用「企业可信IP」）" if data.get("errcode") == 60020 else ""
            raise RuntimeError(f"WeCom message/send failed{hint}: {data}")
        results.append(data)
    return results


def send_pushplus(token: str, title: str, html_content: str, timeout: float = 15.0) -> Dict[str, object]:
    resp = requests.post(
        "https://www.pushplus.plus/send",
        json={
            "token": token,
            "title": title,
            "content": html_content,
            "template": "html",
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 200:
        raise RuntimeError(f"PushPlus send failed: {data}")
    return data


def send_wxpusher(
    app_token: str,
    uid: str,
    title: str,
    html_content: str,
    review_page_url: str = "",
    timeout: float = 15.0,
) -> Dict[str, object]:
    payload: Dict[str, object] = {
        "appToken": app_token,
        "content": html_content,
        "summary": title,
        "contentType": 2,  # HTML
        "uids": [u.strip() for u in uid.split(",") if u.strip()],
    }
    if review_page_url:
        payload["url"] = review_page_url
    resp = requests.post(
        "https://wxpusher.zjiecode.com/api/send/message",
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"WxPusher send failed: {data}")
    items = data.get("data") or []
    failed = [item for item in items if item.get("code") != 1000]
    if failed:
        reasons = "; ".join(f"{item.get('code')}: {item.get('status')}" for item in failed)
        raise RuntimeError(f"WxPusher delivery failed for recipient(s): {reasons}")
    return data


def send_serverchan(sendkey: str, title: str, markdown_content: str, timeout: float = 15.0) -> Dict[str, object]:
    resp = requests.post(
        f"https://sctapi.ftqq.com/{sendkey}.send",
        data={
            "title": title,
            "desp": markdown_content,
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"ServerChan send failed: {data}")
    return data


def send_wechat_notifications(
    config: ServerConfig,
    trade_date: str,
    stocks: Sequence[Mapping[str, object]],
) -> List[str]:
    """
    Send formatted screening report to all configured personal WeChat channels.
    Returns list of channel names that succeeded.
    """
    title = build_push_title(trade_date, stocks)
    html_body = render_wechat_html(trade_date, stocks, review_page_url=config.review_page_url)
    md_body = render_wechat_markdown(trade_date, stocks, review_page_url=config.review_page_url)
    wecom_chunks = render_wecom_text_chunks(trade_date, stocks, review_page_url=config.review_page_url)

    sent_channels: List[str] = []
    errors: List[str] = []

    if config.wecom_corp_id and config.wecom_agent_id and config.wecom_secret:
        try:
            send_wecom_app(
                corp_id=config.wecom_corp_id,
                agent_id=config.wecom_agent_id,
                secret=config.wecom_secret,
                to_user=config.wecom_to_user,
                messages=wecom_chunks,
            )
            sent_channels.append("wecom_app")
            logger.info("WeChat push sent via WeCom App (%d chunk(s)) for %s", len(wecom_chunks), trade_date)
        except Exception as exc:
            errors.append(f"wecom_app: {exc}")
            logger.error("WeCom App send failed: %s", exc)

    if config.pushplus_token:
        try:
            send_pushplus(config.pushplus_token, title, html_body)
            sent_channels.append("pushplus")
            logger.info("WeChat push sent via PushPlus for %s", trade_date)
        except Exception as exc:
            errors.append(f"pushplus: {exc}")
            logger.error("PushPlus send failed: %s", exc)

    if config.wxpusher_app_token and config.wxpusher_uid:
        try:
            send_wxpusher(
                config.wxpusher_app_token,
                config.wxpusher_uid,
                title,
                html_body,
                review_page_url=config.review_page_url,
            )
            sent_channels.append("wxpusher")
            logger.info("WeChat push sent via WxPusher for %s", trade_date)
        except Exception as exc:
            errors.append(f"wxpusher: {exc}")
            logger.error("WxPusher send failed: %s", exc)

    if config.serverchan_sendkey:
        try:
            send_serverchan(config.serverchan_sendkey, title, md_body)
            sent_channels.append("serverchan")
            logger.info("WeChat push sent via ServerChan for %s", trade_date)
        except Exception as exc:
            errors.append(f"serverchan: {exc}")
            logger.error("ServerChan send failed: %s", exc)

    if not sent_channels and errors:
        raise RuntimeError("All configured WeChat channels failed: " + "; ".join(errors))
    if not sent_channels:
        logger.warning(
            "No WeChat push channel configured (set WECOM_* / WXPUSHER_* / PUSHPLUS_TOKEN / SERVERCHAN_SENDKEY)."
        )

    return sent_channels
