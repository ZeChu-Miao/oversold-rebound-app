from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.src.risk_notices import (
    attach_risk_notices_to_stocks,
    classify_title_risk,
    extract_body_clarification_excerpts,
    extract_body_delisting_excerpts,
    fetch_notice_detail,
    invalidate_risk_cache_for_date,
    is_abnormal_or_risk_notice,
    is_qa_clarification,
    notice_detail_url,
    risk_cache_path,
)


class RiskNoticesTests(unittest.TestCase):
    def test_title_risk_classification_and_false_positive_exclusions(self) -> None:
        self.assertEqual(
            classify_title_risk("金科股份:关于公司股票存在可能因股价低于面值被终止上市的第五次风险提示公告", ["终止上市风险提示"]),
            ("退市风险", "high"),
        )
        self.assertEqual(
            classify_title_risk("天普股份:关于实控人收到中国证监会立案告知书的公告", ["违法违规"]),
            ("立案违规", "high"),
        )
        self.assertEqual(
            classify_title_risk("金科股份:关于公司董事长兼总裁无法履职的公告", ["其他"]),
            ("立案违规", "high"),
        )
        self.assertEqual(
            classify_title_risk("华升股份:关于终止发行股份及支付现金购买资产并撤回申请文件的公告", ["增发终止"]),
            ("重组终止", "high"),
        )
        self.assertEqual(
            classify_title_risk("全筑股份:关于股票停牌核查的公告", ["停牌公告"]),
            ("停牌核查", "high"),
        )
        self.assertEqual(
            classify_title_risk("某公司:关于媒体报道的澄清公告", ["澄清公告"]),
            ("独立澄清", "high"),
        )
        self.assertEqual(
            classify_title_risk("某公司:控股股东减持股份计划公告", ["减持"]),
            ("减持/利空", "high"),
        )
        self.assertEqual(
            classify_title_risk(
                "关于上海全筑控股集团股份有限公司有关股价波动事项的监管工作函",
                ["上交所股票监管工作函"],
            ),
            ("立案违规", "high"),
        )
        self.assertEqual(
            classify_title_risk(
                "科森科技:关于公司及相关责任人收到江苏证监局行政监管措施决定书的公告",
                ["其他"],
            ),
            ("立案违规", "high"),
        )
        self.assertEqual(
            classify_title_risk(
                "华达科技:关于持股5%以上股东股份被动出售的预披露公告",
                ["股东/实际控制人股份减持"],
            ),
            ("减持/利空", "high"),
        )
        self.assertEqual(
            classify_title_risk(
                "亚泰集团:关于与重整投资人签署《重整投资协议》暨预重整进展的公告",
                ["其他"],
            ),
            ("减持/利空", "high"),
        )
        self.assertTrue(is_abnormal_or_risk_notice("厦门港务关于股价异动的公告"))
        self.assertFalse(is_abnormal_or_risk_notice("关于股票交易异常波动征询函的回函"))
        # False positives must return None
        self.assertIsNone(
            classify_title_risk(
                "金石资源:关于拟参与乌兰察布市白乃庙铜业有限责任公司破产重整意向投资人公开招募的公告",
                ["其他"],
            )
        )
        self.assertIsNone(
            classify_title_risk("厦门港务:关于签订募集资金三方监管协议的公告", ["签订协议"])
        )
        self.assertIsNone(
            classify_title_risk("某公司:关于股东提前终止减持计划暨减持结果的公告", ["减持"])
        )
        self.assertIsNone(
            classify_title_risk("博菲电气:股票交易异常波动公告", ["股票交易异常波动"])
        )
        self.assertIsNone(
            classify_title_risk(
                "*ST铖昌:关于公司股票交易撤销退市风险警示暨停复牌的公告",
                ["撤销退市风险警示"],
            )
        )

    def test_body_clarification_extracts_real_cooling_quotes_and_skips_boilerplate(self) -> None:
        huasheng_text = """
        重要内容提示：
        公司股票交易于2026年11月30日连续三个交易日收盘价格涨幅偏离值累计超过20%。
        公司所获华为资质认证在全国范围内同类型数量较多，公司是华为众多合作伙伴之一。公司主要根据项目需求采购华为软硬件产品，其中前三季度向华为采购智算服务器金额不足 1000 万元、向华为供货金额不足 100 万元，相关业务规模较小，对公司业绩不构成重大影响，敬请广大投资者注意交易风险，理性决策，审慎投资。
        """
        excerpts = extract_body_clarification_excerpts(huasheng_text)
        self.assertEqual(len(excerpts), 1)
        self.assertIn("相关业务规模较小，对公司业绩不构成重大影响", excerpts[0])
        self.assertNotIn("敬请广大投资者", excerpts[0])

        # Routine abnormal notice with only boilerplate must produce zero hits
        routine_text = """
        一、股票交易异常波动的具体情况
        公司股票连续三个交易日收盘价格跌幅偏离值累计超过20%。
        二、核查情况
        1.经自查，公司生产经营正常。
        2.公司未发现近期公共媒体报道了可能或已经对本公司股票交易价格产生较大影响的未公开重大信息。
        3.公司、控股股东不存在关于本公司的应披露而未披露的重大事项。
        """
        self.assertEqual(extract_body_clarification_excerpts(routine_text), [])

        # Duplicate paragraph between summary and body must be deduplicated
        geer_text = """
        重要内容提示：
         公司 注意到 近期 市场 对 抗量子密码 概念 关注度 较高， 目前 公司 抗量子密码
        相关业务 正处于 市场 推广 初期， 其收入 占比 极小， 对 公司 营业收入 及 利润 贡献
        极其有限， 后续收入 及 利润 情况 存在 重大 不确定性， 敬请 广大 投资者 理性 投资。
        （三）股价敏感信息
        公司注意到近期市场对抗量子密码概念关注度较高，目前公司抗量子密码相关业务正处于市场推广初期，其收入占比极小，对公司营业收入及利润贡献极其有限，后续收入及利润情况存在重大不确定性，敬请广大投资者理性投资。
        """
        geer_excerpts = extract_body_clarification_excerpts(geer_text)
        self.assertEqual(len(geer_excerpts), 1)
        self.assertIn("抗量子密码", geer_excerpts[0])
        self.assertIn("占比极小", geer_excerpts[0])

        # Modifiers between verb and 收入 / 比例 (东信和平 12-11 & 12-05 real wording)
        dongxin_text = """
        3.公司关注到近期市场对“后量子密码”概念关注度较高。经公司核查，截至目前尚未产生后量子密码领域相关收入。公司主营业务未发生重大变化。
        截至2026年第三季度末，公司数字人民币相关业务实现的营业收入占公司当期营业收入比例不足1‰。
        """
        dongxin_excerpts = extract_body_clarification_excerpts(dongxin_text)
        self.assertEqual(len(dongxin_excerpts), 2)
        self.assertIn("尚未产生后量子密码领域相关收入", dongxin_excerpts[0])
        self.assertIn("比例不足1‰", dongxin_excerpts[1])

        # Universal skeleton coverage: low contribution / low ratio / no business / no injection / no cooperation
        general_cases = [
            "相关业务正处于市场推广初期，对公司营业收入及利润贡献极低。",
            "2025年度电子化学品材料业务占主营业务收入比例为4.41%，占比较低。",
            "参股公司处于初创阶段，尚未实际开展经营业务，无明确目标客户。",
            "公司无开展人工智能相关业务的计划，与股东未签订任何框架性合作协议。",
            "未来36个月内，股东不存在通过上市公司借壳上市的计划或安排。",
            "截至目前，公司没有销售国产GPU芯片的收入。",
            "目前公司抗量子密码芯片相关研发处于预研阶段，尚未实现产品化。",
            "截至目前，公司SOFC相关业务未签署正式采购订单，市场传闻内容与公司实际业务不符。",
            "公司的主营业务为影视业务与毛纺织业务，无AI短剧相关业务。",
        ]
        for text in general_cases:
            self.assertTrue(extract_body_clarification_excerpts(text), f"Should match: {text}")

        # Must NOT false-positive on company suffix 有限公司, routine earnings recap, or buyback/pledge
        non_clarify = """
        长虹美菱股份有限公司董事会2026年12月8日。
        2026年前三季度，公司实现营业收入227.68亿元，同比下降10.34%；实现净利润844万元，同比下降98.27%。
        截至本公告披露日，股东已累计增持992,400股，占公司总股本比例为0.031%。
        公司控股股东累计质押12,631万股，占公司总股本的21.52%。
        公司近期关注到市场对国产算力基础设施建设概念的讨论较多，公司的主营业务涵盖计算机信息系统集成，毛利率为12.52%。
        经公司自查，公司未发现可能对公司股票交易价格产生较大影响的需澄清或回应的媒体报道或市场传闻，公司未涉及其他市场热点概念。
        未发现对公司股票交易价格可能产生重大影响的媒体报道或者市场传闻，亦未涉及市场热点概念。
        """
        self.assertEqual(extract_body_clarification_excerpts(non_clarify), [])

        # Skeleton 5: delisting risk warning buried inside risk-warning notice body
        qinghai_text = (
            "2026年1-9月，公司实现营业收入12,245.48万元，净利润为-5,877.90万元。"
            "如公司2026年度经审计的营业收入不足3亿元且利润总额、扣非前后净利润孰低为负值，公司股票将被实施退市风险警示。"
        )
        delist_ex = extract_body_delisting_excerpts(qinghai_text)
        self.assertEqual(len(delist_ex), 1)
        self.assertIn("被实施退市风险警示", delist_ex[0])
        # Delisting threshold sentence must not also trigger concept clarification
        self.assertEqual(extract_body_clarification_excerpts(qinghai_text), [])

    def test_dongmi_qa_clarification_matching_and_exclusions(self) -> None:
        self.assertIsNotNone(
            is_qa_clarification("海洋王：不涉及光刻机光源相关业务 未开展相关技术研发")
        )
        self.assertIsNotNone(
            is_qa_clarification("东信和平：目前未形成后量子密码领域相关收入")
        )
        # Routine replies and investor questions must NOT match
        self.assertIsNone(is_qa_clarification("海洋王：照明产品广泛应用于多类工业场景"))
        self.assertIsNone(is_qa_clarification("冰山冷热：截至2026年12月10日股东人数为131637户"))
        self.assertIsNone(is_qa_clarification("投资者提问：请问公司是否不涉及光刻机业务？"))

    def test_attach_risk_notices_with_mocked_eastmoney_and_cache(self) -> None:
        fake_list = [
            {
                "codes": [{"stock_code": "000656"}],
                "notice_date": "2026-12-14 00:00:00",
                "title": "金科股份:关于公司股票存在可能因股价低于面值被终止上市的第五次风险提示公告",
                "art_code": "AN1",
                "columns": [{"column_name": "终止上市风险提示"}],
            },
            {
                "codes": [{"stock_code": "000656"}],
                "notice_date": "2026-12-11 00:00:00",
                "title": "金科股份:关于公司股票存在可能因股价低于面值被终止上市的第四次风险提示公告",
                "art_code": "AN2",
                "columns": [{"column_name": "终止上市风险提示"}],
            },
            {
                "codes": [{"stock_code": "002786"}],
                "notice_date": "2026-12-11 00:00:00",
                "title": "银宝山新:关于股票交易异常波动的公告",
                "art_code": "AN3",
                "columns": [{"column_name": "股票交易异常波动"}],
            },
        ]
        fake_body = "近期公司关注到中国商飞订单报道。飞机制造业务非公司主营业务，相关订单金额极小，对公司整体经营业绩不构成重大影响。"
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            stocks = [{"code": "000656", "name": "金科股份"}, {"code": "002786", "name": "银宝山新"}]
            with (
                patch("pipeline.src.risk_notices._fetch_notice_list_batch", return_value=fake_list) as m_list,
                patch(
                    "pipeline.src.risk_notices._fetch_stock_candidate_bodies",
                    return_value=({"AN3": fake_body}, False),
                ) as m_body,
                patch("pipeline.src.risk_notices._fetch_stock_dongmi_qa", return_value=[]),
            ):
                out1 = attach_risk_notices_to_stocks(stocks, "2026-12-14", data_dir)
                self.assertEqual(len(out1[0]["riskNotices"]), 1)  # 5th & 4th collapsed to latest 1
                self.assertEqual(out1[0]["riskNotices"][0]["category"], "退市风险")
                self.assertEqual(len(out1[1]["riskNotices"]), 1)
                self.assertEqual(out1[1]["riskNotices"][0]["category"], "概念澄清")
                self.assertIn("非公司主营业务", out1[1]["riskNotices"][0]["excerpt"])
                self.assertEqual(m_list.call_count, 1)
                self.assertEqual(m_body.call_count, 1)

                # Second call for same date & codes hits cache (zero network calls)
                out2 = attach_risk_notices_to_stocks(stocks, "2026-12-14", data_dir)
                self.assertEqual(m_list.call_count, 1)
                self.assertEqual(m_body.call_count, 1)
                self.assertEqual(out2[1]["riskNotices"][0]["category"], "概念澄清")

    def test_include_post_close_includes_next_day_notice_without_polluting_historical_cache(self) -> None:
        fake_list = [
            {
                "codes": [{"stock_code": "002015"}],
                "notice_date": "2026-12-16 00:00:00",
                "title": "协鑫能科:关于公司间接控股股东、实际控制人兼董事因非本公司事项收到中国证监会《立案告知书》的公告",
                "art_code": "AN_NEXT_DAY",
                "columns": [{"column_name": "立案调查"}],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            stocks = [{"code": "002015", "name": "协鑫能科"}]
            with (
                patch("pipeline.src.risk_notices._fetch_notice_list_batch", return_value=fake_list) as m_list,
                patch("pipeline.src.risk_notices._fetch_stock_dongmi_qa", return_value=[]),
            ):
                # Reviewing latest trading day (2026-12-15) with include_post_close=True picks up 2026-12-16 notice
                latest_out = attach_risk_notices_to_stocks(
                    stocks, "2026-12-15", data_dir, include_post_close=True
                )
                self.assertEqual(len(latest_out[0]["riskNotices"]), 1)
                self.assertEqual(latest_out[0]["riskNotices"][0]["category"], "立案违规")
                self.assertEqual(latest_out[0]["riskNotices"][0]["date"], "2026-12-16")
                self.assertEqual(m_list.call_count, 1)

                # Historical mode (include_post_close=False) uses separate cache and strictly blocks 2026-12-16
                hist_out = attach_risk_notices_to_stocks(
                    stocks, "2026-12-15", data_dir, include_post_close=False
                )
                self.assertEqual(hist_out[0]["riskNotices"], [])
                self.assertEqual(m_list.call_count, 2)

                # Invalidation clears both historical and :latest cache keys
                invalidate_risk_cache_for_date(data_dir, "2026-12-15")
                attach_risk_notices_to_stocks(
                    stocks, "2026-12-15", data_dir, include_post_close=True
                )
                self.assertEqual(m_list.call_count, 3)

    def test_notice_detail_url_uses_direct_pdf_and_upgrades_legacy_cache(self) -> None:
        import json

        self.assertEqual(
            notice_detail_url("600606", "AN202612181832882357"),
            "https://pdf.dfcfw.com/pdf/H2_AN202612181832882357_1.pdf",
        )
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            legacy_cache = {
                "bodyCache": {},
                "dayCache": {
                    "2026-12-18": {
                        "fetchedTs": 9999999999.0,
                        "codes": ["600606"],
                        "byCode": {
                            "600606": [
                                {
                                    "category": "退市风险",
                                    "level": "high",
                                    "date": "2026-12-18",
                                    "title": "绿地控股:风险提示",
                                    "excerpt": "",
                                    "url": "https://data.eastmoney.com/notices/detail/600606/AN202612181832882357.html",
                                    "artCode": "AN202612181832882357",
                                },
                                {
                                    "category": "概念澄清",
                                    "level": "clarify",
                                    "date": "2026-12-17",
                                    "title": "互动易/董秘问答：不涉及",
                                    "excerpt": "不涉及。",
                                    "url": "https://vip.stock.finance.sina.com.cn/corp/view/qa.php?id=1",
                                    "artCode": "QA_600606_2026-12-17_12345",
                                },
                            ]
                        },
                    }
                },
            }
            risk_cache_path(data_dir).write_text(json.dumps(legacy_cache), encoding="utf-8")
            out = attach_risk_notices_to_stocks([{"code": "600606"}], "2026-12-18", data_dir)
            notices = out[0]["riskNotices"]
            self.assertEqual(
                notices[0]["url"],
                "https://pdf.dfcfw.com/pdf/H2_AN202612181832882357_1.pdf",
            )
            # Non-Eastmoney Q&A URLs remain untouched
            self.assertEqual(
                notices[1]["url"],
                "https://vip.stock.finance.sina.com.cn/corp/view/qa.php?id=1",
            )

    def test_fetch_notice_detail_merges_pages_normalizes_and_validates(self) -> None:
        with self.assertRaises(ValueError):
            fetch_notice_detail("QA_BAD_ID")

        def fake_get_json(url, params, timeout=8.0, retries=3):
            if params["page_index"] == "1":
                return {
                    "data": {
                        "notice_title": "金科股份:风险提示公告",
                        "notice_date": "2026-12-18 00:00:00",
                        "short_name": "金科股份",
                        "notice_content": "重要提示：\n\n  1、连续十七个交易日\n收盘价低于 1 元。",
                        "page_size": 2,
                        "attach_url_web": "https://pdf.dfcfw.com/pdf/H2_AN_TEST_DETAIL_1.pdf",
                    }
                }
            return {"data": {"notice_content": "二、公司后续安排。\n\n敬请投资者注意风险。"}}

        with patch("pipeline.src.risk_notices._get_json_with_retry", side_effect=fake_get_json) as m_get:
            detail1 = fetch_notice_detail("AN_TEST_DETAIL", code="000656")
            self.assertEqual(detail1["title"], "金科股份:风险提示公告")
            self.assertEqual(detail1["noticeDate"], "2026-12-18")
            self.assertEqual(detail1["pdfUrl"], "https://pdf.dfcfw.com/pdf/H2_AN_TEST_DETAIL_1.pdf")
            self.assertFalse(detail1["truncated"])
            self.assertEqual(len(detail1["paragraphs"]), 4)
            self.assertIn("连续十七个交易日收盘价低于1元。", detail1["paragraphs"][1])
            self.assertEqual(m_get.call_count, 2)

            # Second lookup hits in-memory detail cache
            detail2 = fetch_notice_detail("AN_TEST_DETAIL", code="000656")
            self.assertEqual(detail2["title"], detail1["title"])
            self.assertEqual(m_get.call_count, 2)

            # Structured view detects heading + highlights key delisting fact + builds top keyPoints
            kinds = [b["kind"] for b in detail1["blocks"]]
            self.assertEqual(kinds[0], "heading")
            self.assertEqual(kinds[1], "body")
            self.assertTrue(detail1["blocks"][1]["hasHighlight"])
            self.assertEqual(detail1["keyPoints"][0]["hl"], "high")
            self.assertIn("低于1元", detail1["keyPoints"][0]["text"])

    def test_fetch_notice_detail_mutes_boilerplate_and_highlights_clarification(self) -> None:
        fake_payload = {
            "data": {
                "notice_title": "证通电子:股票交易异常波动公告",
                "notice_date": "2026-12-01 00:00:00",
                "short_name": "证通电子",
                "notice_content": (
                    "证券代码：002197 证券简称：证通电子 公告编号：2026-060\n\n"
                    "本公司及董事会全体成员保证信息披露的内容真实、准确、完整，没有虚假记载、误导性陈述或重大遗漏。\n\n"
                    "特别提示：\n\n"
                    "截至本公告披露日，公司未与华为公司就昇腾业务领域开展合作。敬请广大投资者注意投资风险。\n\n"
                    "特此公告。"
                ),
                "page_size": 1,
                "attach_url_web": "https://pdf.dfcfw.com/pdf/H2_AN_TEST_CLARIFY_1.pdf",
            }
        }
        with patch("pipeline.src.risk_notices._get_json_with_retry", return_value=fake_payload):
            detail = fetch_notice_detail("AN_TEST_CLARIFY", code="002197")
            self.assertEqual(detail["blocks"][0]["kind"], "muted")
            self.assertEqual(detail["blocks"][1]["kind"], "muted")
            self.assertEqual(detail["blocks"][2]["kind"], "heading")
            self.assertEqual(detail["blocks"][3]["kind"], "body")
            self.assertEqual(detail["blocks"][4]["kind"], "muted")
            self.assertEqual(detail["keyPoints"][0]["hl"], "clarify")
            self.assertIn("未与华为公司就昇腾业务领域开展合作", detail["keyPoints"][0]["text"])


if __name__ == "__main__":
    unittest.main()
