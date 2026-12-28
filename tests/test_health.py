from datetime import date

from zsbt import health, market


def by_key(h):
    return {i.key: i for i in h.items}


def test_five_items_and_headline(con):
    h = health.check(market.load(con, "DEMOA"), "ma_cross", {"code": "DEMOA"})
    assert [i.key for i in h.items] == ["hold", "top3", "params", "split", "costs"]
    assert all(i.status in (health.PASS, health.FAIL, health.NA, health.FEW) for i in h.items)
    assert h.headline().startswith(f"能检查的 {h.checked} 项里通过 {h.passed} 项")
    hold = by_key(h)["hold"]
    assert {"rule_dd", "hold_dd"} <= set(hold.numbers)  # 两边的最大回撤都写出来


def test_losing_rule_marks_items_not_applicable(con):
    h = health.check(market.load(con, "DEMOF"), "ma_cross", {"code": "DEMOF", "direction": "short", "max_days": 30},
                     cash=3_000_000)
    assert not h.profitable
    assert h.headline().startswith("这个规则在这段时间没赚钱")
    k = by_key(h)
    assert k["params"].status == health.NA and k["costs"].status == health.NA
    assert k["top3"].status in (health.NA, health.FEW)
    assert "名义金额" in k["hold"].text  # 期货的「一直拿着」写明怎么比


def test_short_period_is_few(con):
    h = health.check(market.load(con, "DEMOA"), "ma_cross", {"code": "DEMOA"},
                     start=date(2024, 1, 2), end=date(2024, 12, 31))
    assert by_key(h)["split"].status == health.FEW


def test_few_round_trips(con):
    h = health.check(market.load(con, "DEMOA"), "ma_cross", {"code": "DEMOA", "short": 20, "long": 120},
                     start=date(2024, 1, 2), end=date(2025, 12, 31))
    k = by_key(h)["top3"]
    assert k.numbers["trips"] < health.MIN_TRIPS_TOP3 and k.status == health.FEW


def test_no_evaluative_words(con):
    banned = ["优秀", "良好", "较差", "推荐", "建议", "值得", "偏强", "偏弱", "偏热", "偏冷", "冷清", "过热", "冰点", "买入信号"]
    for code, tpl in (("DEMOA", "ma_cross"), ("DEMOIDX", "grid"), ("DEMOF", "ma_cross")):
        h = health.check(market.load(con, code), tpl, {"code": code}, cash=3_000_000 if code == "DEMOF" else 1_000_000)
        text = h.headline() + "".join(i.title + i.text for i in h.items)
        assert not [w for w in banned if w in text]


def test_buy_hold_is_not_compared_with_itself(con):
    h = health.check(market.load(con, "DEMOA"), "buy_hold", {"code": "DEMOA"})
    assert by_key(h)["hold"].status == health.NA


def test_all_ten_templates_run_health_check(con):
    from zsbt import strategies
    assert len(strategies.TEMPLATES) == 10
    m = market.load(con, "DEMOA")
    for tpl in strategies.TEMPLATES:
        h = health.check(m, tpl, {"code": "DEMOA"})
        assert [i.key for i in h.items] == ["hold", "top3", "params", "split", "costs"]
