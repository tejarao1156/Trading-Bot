# Vendored code: Kronos

This directory holds an unmodified copy of three files from the Kronos
candle-forecasting model. There is no pip package for Kronos, so the project
vendors the code instead of pinning a version (`pyproject.toml` already does
this for the Webull SDK the other way around, for comparison: see its own
comment on why a published package was chosen there over vendoring).

- **Source**: https://github.com/shiyu-coder/Kronos
- **Commit cloned**: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (2026-04-13)
- **Files vendored, byte for byte, hash-checked against the clone**:
  - `model/__init__.py`
  - `model/kronos.py`
  - `model/module.py`
- **License**: MIT, "Copyright (c) 2025 ShiYu". The full text is in `LICENSE`
  in this directory, copied from the same commit's `LICENSE` file.

## What was NOT changed

Nothing in `model/__init__.py`, `model/kronos.py` or `model/module.py` was
edited. `kronos.py` line 10 reads `from model.module import *`, which means a
caller must put THIS directory (the one holding `model/`) on `sys.path` before
importing `from model import Kronos, KronosTokenizer, KronosPredictor` — the
same thing Kronos's own README example does from its repo root. See
`tbot.compute.kronos_forecast.load_predictor`, which does this via
`sys.path.insert(0, ...)` rather than rewriting the vendored import, so the
vendored files stay a literal copy of upstream.

## A real upstream bug, not a mistake in this repo

Kronos's own code never calls `.eval()` on the tokenizer or the model.
`nn.Module.training` therefore stays `True`, and `module.py`'s attention
layer passes a NONZERO `dropout_p` into
`torch.nn.functional.scaled_dot_product_attention`. PyTorch's CPU and CUDA
SDPA kernels accept a nonzero dropout; the MPS (Apple GPU) kernel raises
`NotImplementedError: scaled_dot_product_attention: dropout_p` on a MPS
tensor unless `dropout_p` is exactly `0.0`. Calling `.eval()` on both the
tokenizer and the model before inference — standard PyTorch inference
practice — sets `self.training = False` everywhere and clears the dropout
probability used at inference, which fixes this. `KronosPredictor.__init__`
(in this vendored `kronos.py`) already auto-selects `cuda -> mps -> cpu` when
`device=None`; nothing here needed to be added for that.

## Why there is no PyPI package

Checked directly against the repo's own file tree: there is no published
package. The README's own import line only works when `model/` is copied
(vendored) into a project, because `model` is a plain folder name, not a
published import namespace.

## Scope

Nothing outside this directory imports `model` directly. The only caller is
`tbot.compute.kronos_forecast.load_predictor`, which is itself never imported
by the live trading path (see `tests/test_kronos_order_boundary.py`).
