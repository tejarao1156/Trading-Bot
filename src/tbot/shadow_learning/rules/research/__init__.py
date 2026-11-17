"""The rule loop's replay side: the modules that import the research replay engine
(``tbot.research.intraday_exit_replay``), the bought-data cache (``tbot.research.opra_cache``)
or contract identity (``tbot.research.opra_symbols``).

They live in a directory named ``research`` on purpose:
``tests/test_intraday_exit_replay.py::test_databento_stays_unreachable_from_the_live_trading_cycle``
fails an import of those three modules from any other directory.
"""
