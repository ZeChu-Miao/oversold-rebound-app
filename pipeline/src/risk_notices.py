from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import requests

logger = logging.getLogger(__name__)

DEFAULT_RISK_LOOKBACK_DAYS = 14
POST_CLOSE_LOOKAHEAD_DAYS = 10
RISK_CACHE_FILENAME = "risk_notices_cache.json"
TODAY_CACHE_TTL_SECONDS = 15 * 60
CST = timezone(timedelta(hours=8))

EASTMONEY_NOTICE_LIST_URL = "https://np-anotice-stock.eastmoney.com/api/security/ann"
EASTMONEY_NOTICE_BODY_URL = "https://np-cnotice-stock.eastmoney.com/api/content/ann"
SINA_BULLETIN_LIST_URL = "https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllBulletin/stockid/{code}.phtml"
SINA_BULLETIN_HOST = "https://vip.stock.finance.sina.com.cn"
SINA_STOCK_NEWS_URL = "https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllNewsStock/symbol/{symbol}.phtml"
EASTMONEY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://data.eastmoney.com/",
    "Connection": "close",
}
SINA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
    "Connection": "close",
}
SINA_BULLETIN_ENTRY_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})&nbsp;<a[^>]+href=['\"](/corp/view/vCB_AllBulletinDetail\.php\?[^'\"]+)['\"][^>]*>([^<]+)</a>",
    re.I,
)
SINA_DONGMI_QA_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})&nbsp;\d{2}:\d{2}&nbsp;&nbsp;<a[^>]+href=['\"]([^'\"]*dongmiqa[^'\"]+)['\"][^>]*>([^<]+)</a>",
    re.I,
)
SINA_CONTENT_DIV_RE = re.compile(r'<div[^>]+id=["\']content["\'][^>]*>(.*?)</div>', re.S | re.I)

_cache_lock = threading.Lock()
_mem_cache: Dict[str, object] = {"mtime": -1.0, "bodyCache": {}, "dayCache": {}}
_detail_cache_lock = threading.Lock()
_detail_cache: Dict[str, Dict[str, object]] = {}
DETAIL_CACHE_MAX_ITEMS = 200
EASTMONEY_ART_CODE_RE = re.compile(r"^AN[0-9A-Za-z_]{6,40}$")

# Priority order for sorting risk items (most severe first)
CATEGORY_PRIORITY: Dict[str, int] = {
    "退市风险": 1,
    "立案违规": 2,
    "重组终止": 3,
    "停牌核查": 4,
    "独立澄清": 5,
    "减持/利空": 6,
    "概念澄清": 7,
}

# 5 Universal Semantic Skeletons for Abnormal-Trading / Risk-Warning Body Text
# Skeleton 1: Low-magnitude / low-impact business metric (e.g. 占比极小/占比较低/贡献极低/金额不足1000万/不构成重大影响)
_METRIC_NOUN = r"(?:收入|营收|金额|规模|订单|占比|比例|比重|贡献|影响)"
_LOW_MAGNITUDE = (
    r"(?:极小|较小|很小|极低|较低|很低|不高|极其有限|非常有限|有限(?!公司|责任|合伙)|微弱|为零"
    r"|(?:不足|不到|不超过|低于)\s*\d+(?:\.\d+)?\s*(?:万元|亿元|%|‰))"
)

CLARIFICATION_BODY_PATTERNS: Tuple[re.Pattern[str], ...] = (
    # Skeleton 1a: Impact negation
    re.compile(
        r"(?:不构成|未构成|不会.{0,14}产生)重大影响"
        r"|对公司.{0,14}(?:影响较小|无重大影响|贡献(?:极其|非常)?有限(?!公司|责任|合伙)|贡献(?:极低|较低|较小|微弱)|不构成重大影响)"
    ),
    # Skeleton 1b: Metric + low-magnitude predicate (0..14 chars apart, excluding unrelated boilerplate)
    re.compile(rf"{_METRIC_NOUN}.{{0,14}}{_LOW_MAGNITUDE}"),
    # Skeleton 2a: Revenue / order / scale / commercialization negation (allows business modifiers between verb and noun)
    re.compile(
        r"(?:尚未|暂未|目前未|至今未|并未|并无|没有|暂无|无|未)(?:实际|正式|直接)?(?:产生|形成|实现|取得|获得|销售).{0,22}(?:收入|营收|销售|订单|利润|规模|产品化|商业化|量产)"
        r"|(?:无|暂无|没有).{0,16}(?:在手订单|相关订单|相关收入|相关业务|直接业务|明确目标客户)"
    ),
    # Skeleton 2b: Business / activity / capability / cooperation negation
    re.compile(
        r"(?:尚未|暂未|目前未|至今未|并未|并无|没有|暂无|无|未)(?:实际|直接)?(?:开展|从事|布局).{0,18}(?:业务|研发|生产|制造|计划)"
        r"|(?:不涉及|未涉及|不包含).{1,24}(?:业务|领域|概念|产品|合作|研发|生产|芯片|算力|机器人|人工智能|光刻|量子|重组)"
        r"|非公司主营业务|不属于公司主营业务|与公司主营业务无(?:直接)?关联"
        r"|不具备.{0,14}(?:能力|技术|资质)|(?:没有|暂无|并无|无).{0,14}(?:技术|研发人员).{0,8}储备"
        r"|(?:不存在|未签订|未签署|尚未签订|尚未签署|暂未达成|未达成|无).{0,14}(?:合作协议|框架(?:性)?合作协议|框架协议|战略合作|直接合作|业务合作|采购订单|正式订单|订单|合同)"
        r"|(?:暂未|尚未|不存在).{0,10}合作(?!伙伴)"
        r"|(?:未|尚未|暂未|并无|没有)与.{1,30}开展.{0,8}(?:合作|业务)"
    ),
    # Skeleton 3: Capital operation / asset injection / backdoor negation
    re.compile(
        r"(?:无|并无|没有|暂无|不存在).{0,18}(?:资产注入|注入.{0,8}资产|借壳上市|重组上市|改变.{0,8}主营业务)"
    ),
    # Skeleton 4: Explicit clarification / rumor denial reference
    re.compile(
        r"(?:进行了|作出|发布).{0,6}澄清说明|针对市场(?:关注|传闻)|市场传言[，,]公司"
        r"|(?:市场传闻|媒体报道|传闻|报道).{0,14}(?:不符|不实)"
    ),
)

# Skeleton 5: Hard risk buried inside risk-warning / abnormal-trading notice body
BODY_DELISTING_RISK_RE = re.compile(
    r"(?:股票)?(?:将|可能|存在).{0,8}被实施退市风险警示"
    r"|面临.{0,8}(?:终止上市|退市风险)"
    r"|存在.{0,8}终止上市.{0,4}风险"
)

BOILERPLATE_SKIP_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"未发现.{0,22}(?:需要澄清|媒体报道|市场传闻|公共传媒)"),
    re.compile(r"(?:亦|也)?未涉及.{0,6}市场热点概念"),
    re.compile(r"不存在.{0,24}应披露而未披露"),
    re.compile(r"没有任何根据.{0,26}应予?以披露而未披露"),
    re.compile(r"不存在.{0,14}(?:虚假记载|违反.{0,6}公平信息披露|买卖公司股票|需要更正|需更正)"),
    re.compile(r"前期披露的信息(?:不存在|未发现)需要更正"),
    re.compile(r"不构成.{0,10}(?:关联交易|重大资产重组|重组上市)"),
    re.compile(r"不涉及.{0,10}(?:重大资产重组|控股股东变更|实际控制人变更|控制权变更|行政处罚)"),
    re.compile(r"不会导致公司合并报表范围发生变更"),
    re.compile(r"不会对公司.{0,16}(?:正常生产经营|持续经营|财务状况|生产经营活动)产生重大影响"),
    re.compile(r"(?:累计增持|增持公司股份|股份回购|回购股份|累计质押|解除质押|补充质押)"),
    re.compile(r"(?:公司|本公告).{0,10}(?:不存在|没有)虚假记载"),
)

TRAILING_DISCLAIMER_RE = re.compile(
    r"[，,。；;]?(?:敬请广大投资者|请广大投资者|特此提醒广大投资者)[^。]*[。]?$"
)

CJK_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff，。、；：！？（）《》“”‘’%])\s+(?=[\u4e00-\u9fff，。、；：！？（）《》“”‘’0-9A-Za-z])")
ALNUM_CJK_SPACE_RE = re.compile(r"(?<=[0-9A-Za-z%])\s+(?=[\u4e00-\u9fff，。、；：！？（）《》“”])")


def risk_cache_path(data_dir: Path) -> Path:
    return data_dir / RISK_CACHE_FILENAME


def notice_detail_url(code: str, art_code: str) -> str:
    """Direct official PDF link so mobile WeChat opens the filing without Eastmoney's broken H5 redirect."""
    if not code or not art_code:
        return ""
    return f"https://pdf.dfcfw.com/pdf/H2_{art_code}_1.pdf"


def _normalize_notice_item_url(code: str, item: Mapping[str, object]) -> Dict[str, object]:
    url = str(item.get("url") or "")
    art_code = str(item.get("artCode") or "")
    if art_code and "data.eastmoney.com/notices/detail/" in url:
        upgraded = dict(item)
        upgraded["url"] = notice_detail_url(code, art_code)
        return upgraded
    return dict(item)


def classify_title_risk(title: str, columns: Sequence[str] = ()) -> Optional[Tuple[str, str]]:
    """
    Classify high-risk disclosures from announcement title and Eastmoney columns.
    Returns (category, level) or None.
    """
    t = (title or "").strip()
    cols_text = " ".join(str(c) for c in columns if c)
    combined = f"{t} {cols_text}"

    # 1. Delisting / ST risk (exclude 撤销退市风险警示 / 摘帽 announcements)
    is_delisting_revoked = any(
        k in t
        for k in (
            "撤销退市风险警示",
            "撤销风险警示",
            "撤销其他风险警示",
            "撤消退市风险警示",
            "撤消风险警示",
        )
    )
    if not is_delisting_revoked and any(
        k in combined
        for k in (
            "终止上市",
            "退市风险",
            "退市整理",
            "实施退市",
            "实施风险警示",
            "实施其他风险警示",
            "实施ST",
            "实施*ST",
            "低于面值",
        )
    ):
        return ("退市风险", "high")

    # 2. Regulatory investigation / sanction / executive incapacity
    is_regulatory_false_positive = any(
        k in t
        for k in (
            "募集资金三方监管协议",
            "募集资金四方监管协议",
            "监管协议",
            "解除留置",
            "解除强制措施",
        )
    )
    if not is_regulatory_false_positive and any(
        k in combined
        for k in (
            "立案告知书",
            "立案调查",
            "行政处罚",
            "行政监管措施",
            "市场禁入",
            "违法违规",
            "监管函",
            "监管工作函",
            "警示函",
            "纪律处分",
            "公开谴责",
            "通报批评",
            "责令改正",
            "无法履职",
            "被留置",
            "采取留置",
            "采取强制措施",
        )
    ):
        return ("立案违规", "high")

    # 3. Terminated M&A / restructuring / private placement
    if any(
        k in combined
        for k in (
            "终止重大资产重组",
            "终止发行股份",
            "终止筹划",
            "终止向特定对象发行",
            "终止收购",
            "撤回申请文件",
            "增发终止",
            "并购重组审核终止",
        )
    ):
        return ("重组终止", "high")

    # 4. Trading suspension for verification / severe abnormal trading
    if any(k in combined for k in ("停牌核查", "严重异常波动")):
        return ("停牌核查", "high")

    # 5. Standalone clarification announcement
    if any(k in t for k in ("澄清公告", "澄清说明", "澄清的公告", "关于媒体报道", "关于市场传闻")):
        return ("独立澄清", "high")

    # 6. Insider share reduction plan / insolvency / profit warning downward revision
    is_reduction_false_positive = any(
        k in t
        for k in (
            "不减持",
            "终止减持",
            "提前终止减持",
            "减持计划实施完毕",
            "减持完毕",
            "减持结果",
            "减持时间届满",
            "减持期限届满",
            "误操作",
            "拟参与",
            "意向投资人招募",
            "意向投资人公开招募",
        )
    )
    if not is_reduction_false_positive and any(
        k in combined
        for k in (
            "减持计划",
            "减持股份计划",
            "减持预披露",
            "拟减持",
            "预减持",
            "被动减持",
            "被动出售",
            "破产重整",
            "申请重整",
            "预重整",
            "债务违约",
            "债务逾期",
            "业绩预亏",
            "业绩预告修正",
            "业绩下修",
        )
    ):
        return ("减持/利空", "high")

    return None


def is_abnormal_or_risk_notice(title: str) -> bool:
    t = title or ""
    if "终止上市" in t or "退市" in t:
        return False
    if any(skip in t for skip in ("询证函", "征询函", "回函")):
        return False
    return "异常波动" in t or "风险提示" in t or "股价异动" in t


def _normalize_notice_text(raw_text: str) -> str:
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
    # Preserve real paragraph breaks (blank line or indented/numbered paragraph start)
    lines = text.split("\n")
    merged: List[str] = []
    buf = ""
    para_start_re = re.compile(
        r"^(?:\s{1,}|\d+[、.．]|[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+、|特别提示|重要内容提示)"
    )
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buf:
                merged.append(buf)
                buf = ""
            continue
        if buf and para_start_re.match(line) and (buf.endswith(("。", "：", ":", "；", "！")) or len(stripped) <= 22):
            merged.append(buf)
            buf = stripped
        else:
            buf = f"{buf} {stripped}" if buf else stripped
    if buf:
        merged.append(buf)

    cleaned_paras: List[str] = []
    for p in merged:
        p = re.sub(r"\s+", " ", p).strip()
        p = CJK_SPACE_RE.sub("", p)
        p = ALNUM_CJK_SPACE_RE.sub("", p)
        cleaned_paras.append(p)
    return "\n".join(cleaned_paras)


def extract_body_delisting_excerpts(raw_text: str, max_excerpts: int = 1) -> List[str]:
    """
    Skeleton 5: Detect explicit delisting risk warnings buried inside general
    risk-warning / abnormal-trading announcement bodies (e.g. annual revenue < 300M *ST warning).
    """
    normalized = _normalize_notice_text(raw_text)
    if not normalized:
        return []

    excerpts: List[str] = []
    for para in normalized.split("\n"):
        for sent in re.split(r"(?<=[。！？])", para):
            sent = sent.strip()
            if len(sent) < 14:
                continue
            if any(k in sent for k in ("撤销退市风险警示", "撤消退市风险警示", "不涉及退市")):
                continue
            if not BODY_DELISTING_RISK_RE.search(sent):
                continue
            snippet = TRAILING_DISCLAIMER_RE.sub("", sent).strip()
            snippet = re.sub(r"^\d+[、.．]\s*", "", snippet)
            if len(snippet) > 180:
                snippet = snippet[:177].rstrip("，,、；;") + "..."
            if not snippet.endswith(("。", "！", "?", "？", "...")):
                snippet += "。"
            excerpts.append(snippet)
            if len(excerpts) >= max_excerpts:
                return excerpts
    return excerpts


def extract_body_clarification_excerpts(raw_text: str, max_excerpts: int = 2) -> List[str]:
    """
    Scan an abnormal-trading / risk-warning announcement body for substantive concept
    clarification or cooling-off statements using 4 universal semantic skeletons.
    """
    normalized = _normalize_notice_text(raw_text)
    if not normalized:
        return []

    excerpts: List[str] = []
    seen_keys: List[str] = []

    for para in normalized.split("\n"):
        # Split long paragraphs into sentences while keeping context
        sentences = [s.strip() for s in re.split(r"(?<=[。！？])", para) if s.strip()]
        for idx, sent in enumerate(sentences):
            if len(sent) < 16:
                continue
            if any(bp.search(sent) for bp in BOILERPLATE_SKIP_PATTERNS):
                continue
            # Avoid duplicating delisting-threshold sentences (e.g. 营收不足3亿元将被实施退市风险警示)
            if BODY_DELISTING_RISK_RE.search(sent):
                continue
            if not any(pat.search(sent) for pat in CLARIFICATION_BODY_PATTERNS):
                continue

            # If this sentence refers to "该业务/上述业务/相关业务", prepend previous short context sentence
            snippet = sent
            if idx > 0 and any(
                ref in sent[:18] for ref in ("该业务", "相关业务", "上述", "其中", "飞机制造", "其收入")
            ):
                prev = sentences[idx - 1]
                if 12 <= len(prev) <= 120 and not any(bp.search(prev) for bp in BOILERPLATE_SKIP_PATTERNS):
                    snippet = f"{prev}{sent}"

            snippet = TRAILING_DISCLAIMER_RE.sub("", snippet).strip()
            # Remove leading numbering like "3." or "3、" or bullet "•"
            snippet = re.sub(r"^(?:[●•·?]\s*)?(?:\d+[、.．]\s*)?", "", snippet)
            if len(snippet) > 180:
                snippet = snippet[:177].rstrip("，,、；;") + "..."
            if not snippet.endswith(("。", "！", "?", "？", "...")):
                snippet += "。"

            # Deduplicate repeated paragraphs between 重要内容提示 and body sections
            dedupe_key = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", snippet)
            if any(
                dedupe_key[:28] in existing or existing[:28] in dedupe_key
                for existing in seen_keys
            ):
                continue

            seen_keys.append(dedupe_key)
            excerpts.append(snippet)
            if len(excerpts) >= max_excerpts:
                return excerpts

    return excerpts


def _load_cache_unlocked(data_dir: Path) -> Tuple[Dict[str, Dict[str, object]], Dict[str, Dict[str, object]]]:
    path = risk_cache_path(data_dir)
    if not path.exists():
        return _mem_cache["bodyCache"], _mem_cache["dayCache"]  # type: ignore[return-value]
    mtime = path.stat().st_mtime
    if mtime != _mem_cache["mtime"]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            _mem_cache["bodyCache"] = payload.get("bodyCache") or {}
            _mem_cache["dayCache"] = payload.get("dayCache") or {}
            _mem_cache["mtime"] = mtime
        except Exception as exc:
            logger.warning("Failed to load risk notice cache %s: %s", path, exc)
    return _mem_cache["bodyCache"], _mem_cache["dayCache"]  # type: ignore[return-value]


def _save_cache_unlocked(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    # Keep cache bounded (latest 1500 body entries, latest 90 day entries)
    body_cache: Dict[str, Dict[str, object]] = _mem_cache["bodyCache"]  # type: ignore[assignment]
    day_cache: Dict[str, Dict[str, object]] = _mem_cache["dayCache"]  # type: ignore[assignment]
    if len(body_cache) > 1500:
        for k in list(body_cache.keys())[:-1500]:
            del body_cache[k]
    if len(day_cache) > 90:
        for k in sorted(day_cache.keys())[:-90]:
            del day_cache[k]

    path = risk_cache_path(data_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(
            {"bodyCache": body_cache, "dayCache": day_cache},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    tmp.replace(path)
    _mem_cache["mtime"] = path.stat().st_mtime


def invalidate_risk_cache_for_date(data_dir: Path, trade_date: str) -> None:
    with _cache_lock:
        _, day_cache = _load_cache_unlocked(data_dir)
        removed = False
        for key in (trade_date, f"{trade_date}:latest"):
            if key in day_cache:
                del day_cache[key]
                removed = True
        if removed:
            try:
                _save_cache_unlocked(data_dir)
            except Exception as exc:
                logger.warning("Failed to persist cache invalidation for %s: %s", trade_date, exc)


def _get_json_with_retry(
    url: str,
    params: Dict[str, str],
    timeout: float = 8.0,
    retries: int = 3,
) -> Dict[str, object]:
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=params, headers=EASTMONEY_HEADERS, timeout=timeout)
            resp.raise_for_status()
            payload = resp.json()
            return payload if isinstance(payload, dict) else {}
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.35 * attempt)
    assert last_exc is not None
    raise last_exc


def _fetch_notice_list_batch(
    codes: Sequence[str],
    begin_date: str,
    end_date: str,
    timeout: float = 8.0,
) -> List[Dict[str, object]]:
    results: List[Dict[str, object]] = []
    for i in range(0, len(codes), 15):
        chunk = codes[i : i + 15]
        for page in range(1, 5):
            payload = _get_json_with_retry(
                EASTMONEY_NOTICE_LIST_URL,
                params={
                    "sr": "-1",
                    "page_size": "100",
                    "page_index": str(page),
                    "ann_type": "A",
                    "client_source": "web",
                    "stock_list": ",".join(chunk),
                    "begin_time": begin_date,
                    "end_time": end_date,
                    "f_node": "0",
                    "s_node": "0",
                },
                timeout=timeout,
            )
            lst = ((payload.get("data") or {}).get("list") or [])
            results.extend(lst)
            if len(lst) < 100:
                break
    return results


def _fetch_notice_body_eastmoney(art_code: str, timeout: float = 8.0) -> str:
    payload = _get_json_with_retry(
        EASTMONEY_NOTICE_BODY_URL,
        params={"art_code": art_code, "client_source": "web", "page_index": "1"},
        timeout=timeout,
        retries=2,
    )
    return str(((payload.get("data") or {}).get("notice_content") or ""))


def _fetch_sina_bulletin_index(code: str, timeout: float = 8.0) -> List[Tuple[str, str, str]]:
    """Return [(date_iso, detail_href, title), ...] from Sina Finance stock bulletin list."""
    url = SINA_BULLETIN_LIST_URL.format(code=code)
    last_exc: Optional[Exception] = None
    for attempt in range(1, 3):
        try:
            resp = requests.get(url, headers=SINA_HEADERS, timeout=timeout)
            resp.raise_for_status()
            resp.encoding = "gbk"
            return [
                (dt, href, html.unescape(title).strip())
                for dt, href, title in SINA_BULLETIN_ENTRY_RE.findall(resp.text)
            ]
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.3)
    assert last_exc is not None
    raise last_exc


def _fetch_sina_bulletin_body(detail_href: str, timeout: float = 8.0) -> str:
    url = detail_href if detail_href.startswith("http") else f"{SINA_BULLETIN_HOST}{detail_href}"
    last_exc: Optional[Exception] = None
    for attempt in range(1, 3):
        try:
            resp = requests.get(url, headers=SINA_HEADERS, timeout=timeout)
            resp.raise_for_status()
            resp.encoding = "gbk"
            m = SINA_CONTENT_DIV_RE.search(resp.text)
            raw = m.group(1) if m else ""
            if not raw:
                return ""
            cleaned = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
            cleaned = re.sub(r"</p\s*>", "\n", cleaned, flags=re.I)
            cleaned = re.sub(r"<[^>]+>", "", cleaned)
            return html.unescape(cleaned)
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.3)
    assert last_exc is not None
    raise last_exc


def _match_sina_href(
    entries: Sequence[Tuple[str, str, str]],
    target_date: str,
    target_title: str,
) -> Optional[str]:
    norm_target = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", target_title)
    target_dt = date.fromisoformat(target_date)
    best_href: Optional[str] = None
    best_score = -1
    for dt_str, href, title in entries:
        try:
            diff_days = abs((date.fromisoformat(dt_str) - target_dt).days)
        except ValueError:
            continue
        if diff_days > 2:
            continue
        if not is_abnormal_or_risk_notice(title):
            continue
        norm_title = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", title)
        score = 0
        if diff_days == 0:
            score += 4
        elif diff_days == 1:
            score += 2
        if ("风险提示" in norm_target and "风险提示" in norm_title) or (
            "异常波动" in norm_target and "异常波动" in norm_title
        ):
            score += 3
        if score > best_score:
            best_score = score
            best_href = href
    return best_href


def _fetch_stock_candidate_bodies(
    code: str,
    candidates: Sequence[Dict[str, object]],
    timeout: float = 8.0,
) -> Tuple[Dict[str, str], bool]:
    """
    Fetch full text for a stock's uncached abnormal/risk notices:
    - Primary: Sina Finance (fast and never throttled on Tencent Cloud IPs)
    - Fallback: Eastmoney detail API (when older historical notice is beyond Sina page 1)
    Returns ({art_code: body_text}, had_failure).
    """
    bodies: Dict[str, str] = {}
    had_failure = False
    sina_entries: List[Tuple[str, str, str]] = []
    try:
        sina_entries = _fetch_sina_bulletin_index(code, timeout=timeout)
    except Exception as exc:
        logger.warning("Sina bulletin index failed for %s: %s", code, exc)

    for cand in candidates:
        art = str(cand["artCode"])
        cand_date = str(cand["date"])
        cand_title = str(cand["title"])
        text = ""
        href = _match_sina_href(sina_entries, cand_date, cand_title) if sina_entries else None
        if href:
            try:
                text = _fetch_sina_bulletin_body(href, timeout=timeout)
            except Exception as exc:
                logger.warning("Sina bulletin body failed for %s (%s): %s", code, art, exc)
        if not text:
            try:
                text = _fetch_notice_body_eastmoney(art, timeout=timeout)
            except Exception as exc:
                had_failure = True
                logger.warning("Fallback Eastmoney body failed for %s (%s): %s", code, art, exc)
                continue
        bodies[art] = text
    return bodies, had_failure


def _infer_sina_symbol(code: str) -> Optional[str]:
    if len(code) != 6 or not code.isdigit():
        return None
    if code.startswith(("600", "601", "603", "605", "688")):
        return f"sh{code}"
    if code.startswith(("000", "001", "002", "003", "300", "301")):
        return f"sz{code}"
    return None


def is_qa_clarification(title: str) -> Optional[str]:
    """
    Check a Sina 董秘问答 (互动易 / 上证e互动) reply title against our universal
    clarification semantic skeletons. Skips investor questions (`投资者提问：...`).
    Returns cleaned clarification text if matched, else None.
    """
    raw = (title or "").strip()
    if not raw or raw.startswith(("投资者提问", "问：", "问:")):
        return None
    body = raw
    for sep in ("：", ":"):
        if sep in body:
            body = body.split(sep, 1)[1].strip()
            break
    if len(body) < 8:
        return None
    if any(bp.search(body) for bp in BOILERPLATE_SKIP_PATTERNS):
        return None
    if any(pat.search(body) for pat in CLARIFICATION_BODY_PATTERNS):
        return body
    return None


def _fetch_stock_dongmi_qa(
    code: str,
    begin_date: str,
    end_date: str,
    timeout: float = 6.0,
) -> List[Dict[str, object]]:
    """Fetch recent 互动易 / 董秘问答 clarification hits for one stock from Sina Finance."""
    symbol = _infer_sina_symbol(code)
    if not symbol:
        return []
    url = SINA_STOCK_NEWS_URL.format(symbol=symbol)
    last_exc: Optional[Exception] = None
    resp_text = ""
    for attempt in range(1, 3):
        try:
            resp = requests.get(url, headers=SINA_HEADERS, timeout=timeout)
            resp.raise_for_status()
            resp.encoding = "gbk"
            resp_text = resp.text
            break
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.25)
    if not resp_text and last_exc is not None:
        raise last_exc

    hits: List[Dict[str, object]] = []
    for dt_str, href, raw_title in SINA_DONGMI_QA_RE.findall(resp_text):
        if not (begin_date <= dt_str <= end_date):
            continue
        clean_title = html.unescape(raw_title).strip()
        excerpt = is_qa_clarification(clean_title)
        if not excerpt:
            continue
        hits.append(
            {
                "category": "概念澄清",
                "level": "clarify",
                "date": dt_str,
                "title": f"互动易/董秘问答：{clean_title}",
                "excerpt": excerpt if excerpt.endswith(("。", "！", "？")) else f"{excerpt}。",
                "url": href,
                "artCode": f"QA_{code}_{dt_str}_{abs(hash(href)) % 100000}",
            }
        )
    return hits


def _fetch_notice_body(art_code: str, timeout: float = 8.0) -> str:
    """Backward-compatible single-art body fetch helper (used by unit tests)."""
    return _fetch_notice_body_eastmoney(art_code, timeout=timeout)


SECTION_HEADING_RE = re.compile(
    r"^(?:(?:重要内容提示|重要提示|特别提示|风险提示|证券停复牌情况)[：:]?$"
    r"|[一二三四五六七八九十]+、.{1,38}$"
    r"|[（(][一二三四五六七八九十]+[）)].{1,36}$)"
)
BOILERPLATE_PARA_RE = re.compile(
    r"(?:^本公司(?:及董事会全体成员|董事会及全体董事)保证"
    r"|^虚假记载、误导性陈述(?:或|或者)重大遗漏"
    r"|^特此公告[。！!]*$"
    r"|^公司指定的信息披露媒体为"
    r"|^敬请广大投资者.{0,24}(?:注意|理性|审慎).{0,12}[。！!]*$)"
)
HEADER_META_PARA_RE = re.compile(
    r"^(?:证券代码|股票简称|证券简称|公告编号|编号)[：:].{0,120}$"
)
HIGH_RISK_FACT_RE = re.compile(
    r"(?:连续[一二三四五六七八九十百\d]+个?交易日.{0,18}低于\s*1\s*元"
    r"|(?:将|可能|存在).{0,8}被实施退市风险警示"
    r"|终止(?:其股票)?上市(?:交易)?|不进入退市整理期"
    r"|收到.{0,22}(?:立案告知书|行政处罚(?:决定书|事先告知书)?|监管(?:工作)?函|警示函|纪律处分|决定书|通知书)"
    r"|被留置|采取留置|采取强制措施|暂时?无法履职"
    r"|终止.{0,28}(?:重大资产重组|发行股份(?:及支付现金)?购买资产|收购|向特定对象发行)|撤回申请文件"
    r"|停牌核查|自.{0,18}开市起停牌|偏离基本面|非理性炒作|快速下跌的风险"
    r"|拟减持.{0,28}(?:股|%)|被动减持|受理(?:公司)?预重整|裁定受理重整|破产重整|债务(?:违约|逾期)|业绩(?:预亏|下修))"
)


def _classify_highlight_sentence(sent: str) -> str:
    s = sent.strip()
    if len(s) < 12:
        return ""
    if any(bp.search(s) for bp in BOILERPLATE_SKIP_PATTERNS):
        return ""
    if "撤销退市风险警示" not in s and "撤消退市风险警示" not in s and "不涉及退市" not in s:
        if HIGH_RISK_FACT_RE.search(s) or BODY_DELISTING_RISK_RE.search(s):
            return "high"
    if any(pat.search(s) for pat in CLARIFICATION_BODY_PATTERNS):
        return "clarify"
    return ""


def _build_structured_notice_view(
    paragraphs: Sequence[str],
    title: str = "",
) -> Tuple[List[Dict[str, object]], List[Dict[str, str]]]:
    """
    Annotate normalized notice paragraphs for visual scanning on mobile:
    - kind: 'heading' | 'muted' | 'body'
    - segments: [{'text': ..., 'hl': '' | 'high' | 'clarify'}] for body paragraphs
    - keyPoints: up to 3 highest-signal verbatim sentences pinned at the top
    """
    blocks: List[Dict[str, object]] = []
    candidates: List[Tuple[int, int, str, str]] = []  # (priority, order, hl, cleaned_text)
    order = 0
    norm_title = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", title or "")

    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        if len(p) <= 46 and not p.endswith(("。", "！", "?", "？")) and SECTION_HEADING_RE.match(p):
            blocks.append({"kind": "heading", "text": p, "segments": []})
            continue
        if HEADER_META_PARA_RE.match(p) and "保证" not in p:
            blocks.append({"kind": "muted", "text": p, "segments": []})
            continue
        if BOILERPLATE_PARA_RE.match(p) and not HIGH_RISK_FACT_RE.search(p):
            blocks.append({"kind": "muted", "text": p, "segments": []})
            continue

        # Handle warranty boilerplate glued onto the end of a meta line
        if (
            "本公司及董事会全体成员保证" in p
            or "本公司董事会及全体董事保证" in p
            or p.startswith("公司指定的信息披露媒体为")
        ) and not HIGH_RISK_FACT_RE.search(p) and not any(pat.search(p) for pat in CLARIFICATION_BODY_PATTERNS):
            blocks.append({"kind": "muted", "text": p, "segments": []})
            continue

        sents = [s for s in re.split(r"(?<=[。！？；])", p) if s]
        segments: List[Dict[str, str]] = []
        has_hl = False
        for sent in sents:
            hl = _classify_highlight_sentence(sent)
            if hl:
                has_hl = True
                clean_pt = TRAILING_DISCLAIMER_RE.sub("", sent).strip()
                clean_pt = re.sub(r"^\d+[、.．]\s*", "", clean_pt).strip()
                norm_pt = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", clean_pt)
                is_title_dup = bool(norm_title and norm_pt and len(norm_pt) <= len(norm_title) + 4 and norm_pt in norm_title)
                ends_cleanly = clean_pt.endswith(("。", "！", "？", "；", "）", ")", "%", "元", "股"))
                if len(clean_pt) >= 12 and not is_title_dup and ends_cleanly:
                    if len(clean_pt) > 150:
                        clean_pt = clean_pt[:147].rstrip("，,、；;") + "..."
                    prio = 0 if hl == "high" else 1
                    candidates.append((prio, order, hl, clean_pt))
                    order += 1
            segments.append({"text": sent, "hl": hl})

        blocks.append({"kind": "body", "text": p, "hasHighlight": has_hl, "segments": segments})

    candidates.sort(key=lambda x: (x[0], x[1]))
    key_points: List[Dict[str, str]] = []
    seen_sigs: List[str] = []
    for _prio, _ord, hl, text in candidates:
        sig = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", text)[:26]
        if sig and any(sig in prev or prev in sig for prev in seen_sigs):
            continue
        seen_sigs.append(sig)
        key_points.append({"text": text, "hl": hl})
        if len(key_points) >= 3:
            break

    return blocks, key_points


def fetch_notice_detail(
    art_code: str,
    code: str = "",
    timeout: float = 10.0,
    max_pages: int = 5,
) -> Dict[str, object]:
    """
    Fetch and format an Eastmoney announcement's full text for the in-page mobile reader
    (stays completely inside WeChat without triggering external browser/PDF prompts).
    """
    clean_art = (art_code or "").strip()
    if not EASTMONEY_ART_CODE_RE.match(clean_art):
        raise ValueError(f"Invalid notice art_code: {art_code}")

    with _detail_cache_lock:
        cached = _detail_cache.get(clean_art)
        if cached is not None:
            return dict(cached)

    first_payload = _get_json_with_retry(
        EASTMONEY_NOTICE_BODY_URL,
        params={"art_code": clean_art, "client_source": "web", "page_index": "1"},
        timeout=timeout,
        retries=2,
    )
    data = first_payload.get("data") or {}
    raw_pages: List[str] = [str(data.get("notice_content") or "")]
    try:
        total_pages = int(data.get("page_size") or 1)
    except (TypeError, ValueError):
        total_pages = 1

    pages_to_fetch = min(max(total_pages, 1), max_pages)
    for page_idx in range(2, pages_to_fetch + 1):
        try:
            payload = _get_json_with_retry(
                EASTMONEY_NOTICE_BODY_URL,
                params={"art_code": clean_art, "client_source": "web", "page_index": str(page_idx)},
                timeout=timeout,
                retries=2,
            )
            page_text = str(((payload.get("data") or {}).get("notice_content") or ""))
            if page_text:
                raw_pages.append(page_text)
        except Exception as exc:
            logger.warning("Failed fetching page %d of notice %s: %s", page_idx, clean_art, exc)
            break

    merged_raw = "\n".join(p for p in raw_pages if p.strip())
    normalized = _normalize_notice_text(merged_raw)
    paragraphs = [p.strip() for p in normalized.split("\n") if p.strip()]
    notice_title = str(data.get("notice_title") or "").strip()
    blocks, key_points = _build_structured_notice_view(paragraphs, title=notice_title)

    pdf_url = str(data.get("attach_url_web") or data.get("attach_url") or "").strip()
    if not pdf_url:
        pdf_url = notice_detail_url(code or "000000", clean_art)

    result: Dict[str, object] = {
        "artCode": clean_art,
        "title": str(data.get("notice_title") or "").strip(),
        "noticeDate": str(data.get("notice_date") or "").strip()[:10],
        "stockName": str(data.get("short_name") or "").strip(),
        "paragraphs": paragraphs,
        "blocks": blocks,
        "keyPoints": key_points,
        "pdfUrl": pdf_url,
        "pageCount": total_pages,
        "truncated": total_pages > pages_to_fetch,
    }

    if paragraphs:
        with _detail_cache_lock:
            if len(_detail_cache) >= DETAIL_CACHE_MAX_ITEMS:
                _detail_cache.pop(next(iter(_detail_cache)), None)
            _detail_cache[clean_art] = dict(result)
    return result


def _dedupe_stock_risks(items: List[Dict[str, object]]) -> List[Dict[str, object]]:
    """
    Collapse repeated notices of the same category (e.g. 5th/4th/3rd delisting warning)
    while keeping distinct events (e.g. delisting + executive incapacity + clarification).
    """
    # Sort newest first inside each category, then by category priority
    sorted_items = sorted(
        items,
        key=lambda x: (
            CATEGORY_PRIORITY.get(str(x.get("category", "")), 99),
            -int(str(x.get("date", "0000-00-00")).replace("-", "") or 0),
        ),
    )
    kept: List[Dict[str, object]] = []
    seen_cats: Dict[str, int] = {}
    seen_arts = set()
    for item in sorted_items:
        art = str(item.get("artCode", ""))
        if art and art in seen_arts:
            continue
        cat = str(item.get("category", ""))
        # Keep only the most recent notice per category (avoid 5x duplicate delisting reminders)
        if seen_cats.get(cat, 0) >= 1:
            continue
        seen_cats[cat] = seen_cats.get(cat, 0) + 1
        if art:
            seen_arts.add(art)
        kept.append(item)
    return kept


def fetch_risk_notices_for_date(
    codes: Sequence[str],
    trade_date: str,
    data_dir: Path,
    lookback_days: int = DEFAULT_RISK_LOOKBACK_DAYS,
    timeout: float = 8.0,
    include_post_close: bool = False,
) -> Dict[str, List[Dict[str, object]]]:
    """
    Return {code: [risk_notice_dict, ...]} for the given codes as of `trade_date`
    looking back `lookback_days` calendar days.
    - When `include_post_close=False` (default, historical review & strict backtesting):
      strictly enforces `notice_date <= trade_date` (no lookahead bias).
    - When `include_post_close=True` (reviewing the latest trading day):
      extends the upper bound to include already-published post-close notices whose
      statutory `notice_date` is stamped for the next trading day (T+1 / Monday / post-holiday),
      and uses a separate TTL-bound cache key (`<trade_date>:latest`) so historical cache stays clean.
    """
    unique_codes = sorted({str(c).strip() for c in codes if str(c).strip()})
    if not unique_codes:
        return {}

    now_cst = datetime.now(CST)
    today_iso = now_cst.date().isoformat()
    now_ts = time.time()
    cache_key = f"{trade_date}:latest" if include_post_close else trade_date

    with _cache_lock:
        body_cache, day_cache = _load_cache_unlocked(data_dir)
        cached_day = day_cache.get(cache_key)
        if cached_day:
            cached_codes = set(cached_day.get("codes") or [])
            fetched_ts = float(cached_day.get("fetchedTs") or 0.0)
            if include_post_close:
                is_fresh = (now_ts - fetched_ts) < TODAY_CACHE_TTL_SECONDS
            else:
                is_fresh = (trade_date < today_iso) or ((now_ts - fetched_ts) < TODAY_CACHE_TTL_SECONDS)
            if is_fresh and set(unique_codes).issubset(cached_codes):
                by_code = cached_day.get("byCode") or {}
                return {
                    c: [_normalize_notice_item_url(c, it) for it in by_code.get(c, [])]
                    for c in unique_codes
                }

    anchor = date.fromisoformat(trade_date)
    begin_date = (anchor - timedelta(days=lookback_days)).isoformat()
    if include_post_close:
        notice_end_date = (max(anchor, now_cst.date()) + timedelta(days=POST_CLOSE_LOOKAHEAD_DAYS)).isoformat()
        qa_end_date = max(trade_date, today_iso)
    else:
        notice_end_date = trade_date
        qa_end_date = trade_date

    raw_notices = _fetch_notice_list_batch(unique_codes, begin_date, notice_end_date, timeout=timeout)

    risks_by_code: Dict[str, List[Dict[str, object]]] = {c: [] for c in unique_codes}
    body_candidates: Dict[str, List[Dict[str, object]]] = {}

    for it in raw_notices:
        codes_arr = it.get("codes") or []
        if not codes_arr or not isinstance(codes_arr[0], dict):
            continue
        code = str(codes_arr[0].get("stock_code") or "").strip()
        if code not in risks_by_code:
            continue
        notice_dt = str(it.get("notice_date") or "")[:10]
        if not notice_dt or notice_dt > notice_end_date or notice_dt < begin_date:
            continue
        title = str(it.get("title") or "").strip()
        art_code = str(it.get("art_code") or "").strip()
        cols = [
            str(c.get("column_name") or "").strip()
            for c in (it.get("columns") or [])
            if isinstance(c, dict)
        ]

        # Tier 1: title & column classification
        title_hit = classify_title_risk(title, cols)
        if title_hit:
            cat, level = title_hit
            risks_by_code[code].append(
                {
                    "category": cat,
                    "level": level,
                    "date": notice_dt,
                    "title": title,
                    "excerpt": "",
                    "url": notice_detail_url(code, art_code),
                    "artCode": art_code,
                }
            )

        # Tier 2: candidate abnormal-trading / risk-warning notices for full-text clarification scan
        if art_code and is_abnormal_or_risk_notice(title):
            lst = body_candidates.setdefault(code, [])
            if len(lst) < 2:  # scan at most latest 2 abnormal/risk notices per stock
                lst.append(
                    {
                        "code": code,
                        "date": notice_dt,
                        "title": title,
                        "artCode": art_code,
                    }
                )

    # Identify uncached art_codes grouped by stock code (1 Sina index call per stock)
    to_fetch_by_code: Dict[str, List[Dict[str, object]]] = {}
    with _cache_lock:
        body_cache, _ = _load_cache_unlocked(data_dir)
        for code, cand_list in body_candidates.items():
            uncached = [c for c in cand_list if str(c["artCode"]) not in body_cache]
            if uncached:
                to_fetch_by_code[code] = uncached

    fetched_parsed: Dict[str, Dict[str, List[str]]] = {}
    had_body_failure = False
    if to_fetch_by_code:
        with ThreadPoolExecutor(max_workers=min(5, len(to_fetch_by_code))) as pool:
            fut_map = {
                pool.submit(_fetch_stock_candidate_bodies, code, cands, timeout): code
                for code, cands in to_fetch_by_code.items()
            }
            for fut in as_completed(fut_map):
                code = fut_map[fut]
                try:
                    bodies_map, failed = fut.result()
                    if failed:
                        had_body_failure = True
                    for art, raw_body in bodies_map.items():
                        fetched_parsed[art] = {
                            "excerpts": extract_body_clarification_excerpts(raw_body),
                            "delistingExcerpts": extract_body_delisting_excerpts(raw_body),
                        }
                except Exception as exc:
                    had_body_failure = True
                    logger.warning("Failed to fetch candidate bodies for %s: %s", code, exc)

    # Also scan recent 14-day 互动易/董秘问答 (Sina dongmiqa) for concept denials not in official notices
    with ThreadPoolExecutor(max_workers=min(8, len(unique_codes))) as pool:
        qa_futs = {
            pool.submit(_fetch_stock_dongmi_qa, code, begin_date, qa_end_date, timeout): code
            for code in unique_codes
        }
        for fut in as_completed(qa_futs):
            code = qa_futs[fut]
            try:
                qa_hits = fut.result()
                if qa_hits:
                    risks_by_code[code].extend(qa_hits)
            except Exception as exc:
                logger.warning("Failed to fetch 互动易 Q&A for %s: %s", code, exc)

    with _cache_lock:
        body_cache, day_cache = _load_cache_unlocked(data_dir)
        for art, parsed in fetched_parsed.items():
            body_cache[art] = parsed

        for code, cand_list in body_candidates.items():
            for cand in cand_list:
                art = str(cand["artCode"])
                cached_entry = body_cache.get(art) or {}
                delisting_excerpts = cached_entry.get("delistingExcerpts") or []
                if delisting_excerpts:
                    risks_by_code[code].append(
                        {
                            "category": "退市风险",
                            "level": "high",
                            "date": str(cand["date"]),
                            "title": str(cand["title"]),
                            "excerpt": " ".join(delisting_excerpts),
                            "url": notice_detail_url(code, art),
                            "artCode": art,
                        }
                    )
                excerpts = cached_entry.get("excerpts") or []
                if excerpts:
                    risks_by_code[code].append(
                        {
                            "category": "概念澄清",
                            "level": "clarify",
                            "date": str(cand["date"]),
                            "title": str(cand["title"]),
                            "excerpt": " ".join(excerpts),
                            "url": notice_detail_url(code, art),
                            "artCode": art,
                        }
                    )

        deduped = {code: _dedupe_stock_risks(items) for code, items in risks_by_code.items()}

        # Only cache the day result if all candidate bodies succeeded (prevents caching partial misses)
        if not had_body_failure:
            prev_day = day_cache.get(cache_key) or {}
            merged_codes = sorted(set(prev_day.get("codes") or []) | set(unique_codes))
            merged_by_code = dict(prev_day.get("byCode") or {})
            merged_by_code.update(deduped)
            day_cache[cache_key] = {
                "fetchedTs": now_ts,
                "codes": merged_codes,
                "byCode": merged_by_code,
            }
        try:
            _save_cache_unlocked(data_dir)
        except Exception as exc:
            logger.warning("Failed to save risk notice cache: %s", exc)

    return deduped


def attach_risk_notices_to_stocks(
    stocks: Sequence[Mapping[str, object]],
    trade_date: str,
    data_dir: Path,
    lookback_days: int = DEFAULT_RISK_LOOKBACK_DAYS,
    include_post_close: bool = False,
) -> List[Dict[str, object]]:
    """
    Attach `riskNotices` to each stock dict for webpage display.
    Fails gracefully (empty list) if upstream announcement API is unreachable.
    """
    codes = [str(s.get("code", "")).strip() for s in stocks if s.get("code")]
    risks_map: Dict[str, List[Dict[str, object]]] = {}
    if codes and trade_date:
        try:
            risks_map = fetch_risk_notices_for_date(
                codes=codes,
                trade_date=trade_date,
                data_dir=data_dir,
                lookback_days=lookback_days,
                include_post_close=include_post_close,
            )
        except Exception as exc:
            logger.warning("Risk notice enrichment skipped for %s: %s", trade_date, exc)

    enriched: List[Dict[str, object]] = []
    for item in stocks:
        row = dict(item)
        code = str(row.get("code", "")).strip()
        row["riskNotices"] = risks_map.get(code, [])
        enriched.append(row)
    return enriched
