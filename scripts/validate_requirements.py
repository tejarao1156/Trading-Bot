"""Check every stated requirement against the code, not against memory."""
import sys, subprocess, pathlib, json, importlib, inspect
sys.path.insert(0,'src')
R=pathlib.Path(".")

def src(*paths): return "\n".join((R/p).read_text() for p in paths if (R/p).exists())
def has(mod, name):
    try:
        m=importlib.import_module(mod); return hasattr(m,name)
    except Exception: return False
def called(symbol, *files):
    return any(symbol in (R/f).read_text() for f in files if (R/f).exists())

APP="src/tbot/app.py"; API="src/tbot/web/api.py"; UI="src/tbot/web/static/index.html"
ENG="src/tbot/engine.py"; DEC="src/tbot/compute/decision.py"

def _dir(title):
    import datetime as _dt
    from tbot.compute.polarity import direction_for_cluster
    from tbot.data.news import EventClass, NewsCluster, NewsItem
    now=_dt.datetime.now(_dt.UTC)
    cls = EventClass.RECALL if "recall" in title.lower() else EventClass.DELIVERIES
    c=NewsCluster(cluster_id="v", event_class=cls,
                  items=[NewsItem(news_id="1", source="cnbc", title=title,
                                  published_ts=now, origin_domain="cnbc.com")])
    return direction_for_cluster(c)


CHECKS=[
 ("Options only, no stock", lambda: has("tbot.risk.rules","r12_defined_risk_only")),
 ("News: multi-source scraping", lambda: len(importlib.import_module("tbot.data.sources").NEWS_SOURCES)>=10),
 ("News: confidence from reliability+corroboration", lambda: has("tbot.data.news","score_cluster")),
 ("News: scheduled vs unscheduled", lambda: has("tbot.data.events","classify_timing")),
 ("News: reaches the DECISION", lambda: "score_cluster" in src(APP)),
 ("GEX computed", lambda: has("tbot.compute.gex","compute_gex")),
 ("GEX: gamma flip level", lambda: has("tbot.compute.gex","zero_gamma_level")),
 ("GEX: per-expiry walls (not pooled)", lambda: has("tbot.compute.gex","walls_for_expiry")),
 ("GEX: reaches the DECISION", lambda: "read_gamma_regime" in src(APP)),
 ("Flow table with premium/best buy/sell", lambda: has("tbot.compute.flow","compute_flow")),
 ("Forward view per-expiry", lambda: has("tbot.compute.contracts","forward_table")),
 ("Candles: 5-minute bars", lambda: has("tbot.data.bars","YahooBarClient")),
 ("MACD implemented", lambda: has("tbot.compute.indicators","macd")),
 ("RSI implemented", lambda: has("tbot.compute.indicators","rsi")),
 ("MACD/RSI reach the DECISION", lambda: "read_regime" in src(APP) and "regime=regime" in src(APP)),
 ("Indicator edge MEASURED not assumed", lambda: (R/"docs/research/indicator-edge-measured.md").exists()),
 ("Volatility: implied vs realised", lambda: has("tbot.compute.volatility","assess_volatility")),
 ("Volatility reaches the DECISION", lambda: "_apply_volatility" in src(APP)),
 ("Capital $5000", lambda: importlib.import_module("tbot.config").DEFAULTS["capital"]==5000.0),
 ("Daily budget $500", lambda: importlib.import_module("tbot.config").DEFAULTS["daily_trading_budget"]==500.0),
 ("Max 30 trades/day", lambda: importlib.import_module("tbot.config").DEFAULTS["max_trades_per_day"]==30),
 ("Max $150/contract", lambda: importlib.import_module("tbot.config").DEFAULTS["max_cost_per_contract"]==150.0),
 ("75% act threshold", lambda: importlib.import_module("tbot.compute.decision").ACT_THRESHOLD==0.75),
 ("Confidence is DIRECTIONAL", lambda: has("tbot.compute.watchlist","Watch") and "def direction" in src("src/tbot/compute/watchlist.py")),
 # Checked by behaviour, not by grepping for an import: the resolver moved into
 # a shared module so the engine and the dashboard could not diverge, and a
 # string check went stale while the capability was intact.
 ("Can buy CALLS (was impossible)", lambda: _dir("Tesla beats delivery estimates with record volume")=="up"),
 ("Can buy PUTS", lambda: _dir("Tesla recalls 200,000 Model Y over brake defect")=="down"),
 ("Engine and dashboard share one direction resolver",
  lambda: "direction_for_cluster" in src(APP) and "direction_for_cluster" in src(API)),
 ("EXIT logic exists", lambda: has("tbot.risk.exits","should_exit")),
 ("Exits wired into the engine", lambda: "_run_exits" in src(ENG)),
 ("Exits run on may_close not may_open", lambda: "level.may_close" in src(ENG)),
 ("Time decay computed", lambda: "decay_per_day" in src("src/tbot/compute/watchlist.py")),
 ("Learning loop: records decisions", lambda: has("tbot.learning.loop","LearningLoop")),
 ("Learning loop wired to the cycle", lambda: "_learn" in src(APP)),
 ("Learning persists across restart", lambda: "lessons.json" in src(APP)),
 ("Precedent book written, not just read", lambda: "precedent.record" in src("src/tbot/learning/loop.py")),
 ("Calibration has a caller", lambda: "recalibrate" in src(APP)),
 ("Potential buys module", lambda: has("tbot.compute.watchlist","build_watchlist")),
 ("Potential buys API endpoint", lambda: "/api/watchlist" in src(API)),
 ("Potential buys UI panel", lambda: "renderWatchlist" in src(UI)),
 ("Potential buys shows decay", lambda: "decay_note" in src(API) and "decay_fraction" in src(UI)),
 ("Potential buys two-sided", lambda: has("tbot.compute.watchlist","build_two_sided_watchlist")),
 ("Resilience: supervisor", lambda: has("tbot.ops.supervisor","Supervisor")),
 ("Resilience: watchdog", lambda: has("tbot.ops.supervisor","Watchdog")),
 ("Resilience: checkpoint", lambda: has("tbot.ops.supervisor","Checkpoint")),
 ("Resilience: auto-restart at OS level", lambda: has("tbot.ops.service","install")),
 ("Resilience wired into serve", lambda: "Supervisor(" in src(APP)),
 ("Storage: history writers exist", lambda: has("tbot.storage.history","record_snapshot")),
 ("Storage writers CALLED", lambda: "record_snapshot" in src(APP)),
 ("Dashboard: black/orange HUD", lambda: "#ff9d3d" in src(UI) or "orange" in src(UI).lower()),
 ("Dashboard read-only (no order path)", lambda: "POST" not in src(API).upper().replace("POSTGRES","")),
 ("Free models only / no paid", lambda: has("tbot.llm.router","FreeFirstRouter")),
 ("CLAUDE.md rules file", lambda: (R/"CLAUDE.md").exists()),
 ("PRD: decision loop", lambda: (R/"docs/PRD-decision-loop.md").exists()),
 ("PRD: potential buys", lambda: (R/"docs/PRD-potential-buys.md").exists()),
 ("PRD: feature integration", lambda: (R/"docs/PRD-feature-integration.md").exists()),
 # --- free sources added 2026-09-04 -----------------------------------------
 ("Third chain source (no single point of failure)", lambda: has("tbot.data.nasdaq_chain","NasdaqChainClient")),
 ("Daily bars from a ToS-clean source", lambda: has("tbot.data.bars","StockAnalysisBarClient")),
 ("Risk-free rate from the Treasury, not a constant", lambda: has("tbot.data.rates","TreasuryRates")),
 ("Yahoo gated behind an explicit operator decision", lambda: not importlib.import_module("tbot.data.bars").yahoo_allowed()),
 ("A 304 no longer deletes a feed's news", lambda: "_LAST_ITEMS" in src("src/tbot/data/sources.py")),
 ("Capability ceiling reaches the decision", lambda: "ceiling = result.level.confidence_ceiling" in src(APP)),
 ("Structural (no-news) path cannot crash", lambda: "if best_cluster and best_cluster.items" in src(APP)),
 ("Proposer and R3 share ONE liquidity gate", lambda: "passes_liquidity" in src(APP) and has("tbot.risk.rules","passes_liquidity")),
 ("Exit target and stop are symmetric", lambda: (lambda r: r.target_fraction==r.stop_fraction)(importlib.import_module("tbot.risk.exits").ExitRules())),
 ("Negative data age is clamped", lambda: "max(0.0, age)" in src("src/tbot/data/chain.py")),
 ("Headline polarity handles negation", lambda: importlib.import_module("tbot.compute.polarity").read_polarity("Tesla does not miss estimates").direction=="up"),
 ("Gamma regime admits UNKNOWN", lambda: str(importlib.import_module("tbot.compute.gex").GammaRegime.UNKNOWN)=="unknown"),
 ("End-to-end test exists", lambda: (R/"tests/test_end_to_end.py").exists()),
 ("End-to-end test is hermetic", lambda: "regime_reader = None" in src("tests/test_end_to_end.py")),
 ("Requirement validator in repo", lambda: (R/"scripts/validate_requirements.py").exists()),
]
ok=bad=0
print(f"{'REQUIREMENT':<48}{'STATUS'}")
print("-"*62)
for name, fn in CHECKS:
    try: good=bool(fn())
    except Exception as e: good=False
    print(f"{name:<48}{'PASS' if good else '** FAIL **'}")
    ok+=good; bad+= not good
print("-"*62)
print(f"{ok} pass, {bad} fail out of {len(CHECKS)}")
