import json
import os
import time
from functools import partial
from inspect import signature

from inference import action_block


class LocalPolicy:
    def __init__(self, directory):
        os.environ["VLLM_PLUGINS"] = "gui_jev_pointer"
        os.environ["VLLM_BATCH_INVARIANT"] = "1"
        os.environ["VLLM_WORKER_MULTIPROC_METHOD"] = "spawn"
        from gui_jev_pointer.image_cache import IMAGE_SIZE, ImageCache
        from gui_jev_pointer.pointer_native import PointerNativeEncoder
        from gui_jev_pointer.protocol import decode_readout
        from gui_jev_pointer.serve import prepare
        from vllm import LLM, PoolingParams

        self.contract = json.loads((directory / "gui_contract.json").read_text())
        profile = {"policy_mode": "type_free"} if "policy_mode" in signature(PointerNativeEncoder).parameters else {}
        self.encoder = PointerNativeEncoder("policy", str(directory), **profile)
        if self.encoder.marker_ids != self.contract["marker_ids"] or self.encoder.profile["policy_mode"] != "type_free":
            raise ValueError("Checkpoint and type-free encoder do not match")
        self.prepare = prepare
        self.decode = (partial(decode_readout, disabled_actions=("type",))
                       if "disabled_actions" in signature(decode_readout).parameters else decode_readout)
        self.cache = ImageCache()
        self.pool = PoolingParams(task="token_embed")
        self.limit = 32768
        self.engine = LLM(
            model=str(directory), runner="pooling", worker_cls="gui_jev_pointer.worker.PointerWorker",
            dtype="bfloat16", tensor_parallel_size=1, max_model_len=self.limit, max_num_seqs=1,
            max_num_batched_tokens=self.limit, enforce_eager=True, enable_prefix_caching=False,
            enable_chunked_prefill=False, gpu_memory_utilization=0.85, limit_mm_per_prompt={"image": 5, "video": 0},
            mm_processor_cache_gb=0.5, attention_config={"backend": "FLASH_ATTN"},
            mm_processor_kwargs={"size": IMAGE_SIZE}, gdn_prefill_backend="triton",
            safetensors_load_strategy="eager", async_scheduling=False,
        )

    def __call__(self, payload, timeout):
        deadline = time.monotonic() + timeout
        prompt, expected, grid = self.prepare(payload, self.encoder, self.limit, image_cache=self.cache)
        if time.monotonic() >= deadline:
            raise TimeoutError("Inference deadline exceeded")
        out, = self.engine.encode(prompt, pooling_task="token_embed", pooling_params=self.pool, use_tqdm=False)
        if time.monotonic() >= deadline:
            raise TimeoutError("Inference deadline exceeded")
        if list(out.prompt_token_ids) != expected:
            raise ValueError("Multimodal token sequence does not match the encoder")
        return action_block(self.decode(out.outputs.data.cpu(), self.contract, grid))
