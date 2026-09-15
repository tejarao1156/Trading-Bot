import datetime as dt


def _hot_chart(rsi=72.0):
    from tbot.compute.regime import Extension, Momentum, Regime
    return Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                  rsi=rsi, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                  bars_used=300)


def test_structural_path_ignores_the_live_chart_cap(snapshot):
    from tbot.app import decision_levels
    from tbot.compute.decision import SHOW_THRESHOLD, rank_contracts, score_contract
    from tbot.compute.marketview import build_view
    from tbot.config import load_config

    cfg = {**load_config(env={}), "dry_run": False}
    cap, bar = decision_levels(cfg)
    print("\nshipped config live: chart_cap=%.2f act_threshold=%.2f show=%.2f"
          % (cap, bar, SHOW_THRESHOLD))

    closes = [300.0]
    for i in range(29):
        closes.append(closes[-1] * (1.06 if i % 2 else 1 / 1.06))

    view = build_view(snapshot, [],
                      now=snapshot.ingest_ts,
                      chart=_hot_chart(), sources_agreeing=2,
                      daily_closes=closes, confidence_ceiling=1.0)
    print("carried_by=%r reading=%.4f blockers=%r"
          % (view.carried_by, view.reading.confidence, view.reading.blockers))
    print("accuracy score=%.4f tradeable=%s age=%.0fs"
          % (view.accuracy.score, view.accuracy.is_tradeable, snapshot.data_age_s))

    rows, funnel = view.affordable_funnel(config=cfg, max_cost=250.0,
                                          dte_max=45, limit=400)
    print("affordable rows:", len(rows), funnel)
    scored = [score_contract(r, view.reading, precedent=None, regime=view.chart,
                             data=view.accuracy, gamma=view.gamma,
                             chart_cap=cap, act_threshold=bar) for r in rows]
    scored.sort(key=lambda s: -s.confidence)
    for s in scored[:6]:
        print("   %s conv=%.4f conf=%.4f action=%s carried=%s blockers=%r"
              % (s.row.occ_symbol, s.conviction_factor, s.confidence,
                 s.action, s.carried_by, s.blockers))
        for line in s.reasons:
            print("        .", line)
        break
    print("max conviction:", max(s.conviction_factor for s in scored))
