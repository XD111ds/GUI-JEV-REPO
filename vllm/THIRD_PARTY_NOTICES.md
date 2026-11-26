# Third-party notices

The files in `src/gui_jev_pointer/fla_zero/` are derived from the FLA operators in [vLLM v0.19.1](https://github.com/vllm-project/vllm/tree/v0.19.1/vllm/model_executor/layers/fla/ops). Those operators incorporate code from [flash-linear-attention](https://github.com/fla-org/flash-linear-attention). Original SPDX and copyright notices are retained in the source files.

GUI-JEV sets masked boundary loads to zero in `chunk_delta_h.py`, `chunk_o.py`, `chunk_scaled_dot_kkt.py`, `cumsum.py`, `l2norm.py`, `solve_tril.py` and `wy_fast.py`. It also fixes the KKT tile size, warp count and pipeline depth in `chunk_scaled_dot_kkt.py`. These operators are loaded only in the GUI-JEV worker process.

See [vLLM's Apache-2.0 license](licenses/vllm-Apache-2.0.txt) and the [flash-linear-attention MIT license](licenses/flash-linear-attention-MIT.txt). These notices apply to the third-party operators listed above.
