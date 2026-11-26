import argparse
import json
import threading
import time
import uuid
from pathlib import Path

from .check import check_registration
from .image_cache import IMAGE_SIZE, ImageCache
from .pointer_native import PointerNativeEncoder, prepare


def create_app(engine, encoder, name, context_length):
    from fastapi import FastAPI, HTTPException
    from vllm import PoolingParams

    from .grounding import decode_grounding, parse_request
    from .protocol import decode_readout

    app = FastAPI(title="GUI-JEV")
    cache = ImageCache()
    lock = threading.Lock()
    params = PoolingParams(task="token_embed")
    disabled = ("type",) if encoder.profile["policy_mode"] == "type_free" else ()

    def infer(body, grounding=False):
        with lock:
            try:
                prompt, expected, grid = prepare(
                    body, encoder, context_length, image_cache=cache, grounding=grounding
                )
            except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError) as error:
                raise HTTPException(422, str(error)) from error
            (result,) = engine.encode(
                prompt, pooling_task="token_embed", pooling_params=params, use_tqdm=False
            )
            if list(result.prompt_token_ids) != expected:
                raise RuntimeError("vLLM multimodal tokens differ from the native encoder")
            raw = result.outputs.data.cpu()
            if grounding:
                return decode_grounding(raw, encoder.contract, grid), len(expected)
            return decode_readout(raw, encoder.contract, grid, disabled_actions=disabled), len(expected)

    @app.get("/health")
    def health():
        try:
            engine.llm_engine.engine_core.ensure_alive()
        except Exception as error:
            raise HTTPException(503, "vLLM engine unavailable") from error
        return {
            "status": "ok",
            "model": name,
            "policy_mode": encoder.profile["policy_mode"],
            "disabled_actions": list(disabled),
            "grounding_mode": "legacy",
        }

    @app.get("/v1/models")
    def models():
        return {"object": "list", "data": [{"id": name, "object": "model", "owned_by": "local"}]}

    @app.post("/predict")
    def predict(body: dict):
        response, _ = infer(body)
        return response

    @app.post("/v1/chat/completions")
    def complete(body: dict):
        try:
            request = parse_request(body, name)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise HTTPException(422, str(error)) from error
        point, tokens = infer(request, grounding=True)
        content = {
            "action": {
                "name": "click",
                "button": "left",
                "click_type": "single",
                "x": point["x"],
                "y": point["y"],
            }
        }
        return {
            "id": "chatcmpl-" + uuid.uuid4().hex,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": json.dumps(content)},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": tokens, "completion_tokens": 0, "total_tokens": tokens},
        }

    return app


def main():
    parser = argparse.ArgumentParser(description="Serve GUI-JEV structured action and grounding predictions")
    parser.add_argument(
        "--model", type=Path, required=True, help="Directory containing the merged GUI-JEV weights"
    )
    parser.add_argument("--served-model-name", default="gui-jev")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--policy-mode", choices=["type_free", "type_allowed"], default="type_free")
    parser.add_argument("--max-model-len", type=int, default=32768)
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.85)
    args = parser.parse_args()
    if (
        not args.model.is_dir()
        or not 0 < args.gpu_memory_utilization <= 1
        or not 0 < args.max_model_len <= 32768
    ):
        parser.error(
            "Expected a local model directory, a memory fraction in (0,1], and context length in [1,32768]"
        )

    check_registration()
    import uvicorn
    from vllm import LLM

    encoder = PointerNativeEncoder("policy", args.model, args.policy_mode)
    engine = LLM(
        model=str(args.model.resolve()),
        runner="pooling",
        worker_cls="gui_jev_pointer.worker.PointerWorker",
        dtype="bfloat16",
        tensor_parallel_size=1,
        max_model_len=args.max_model_len,
        max_num_seqs=1,
        max_num_batched_tokens=args.max_model_len,
        enforce_eager=True,
        enable_prefix_caching=False,
        enable_chunked_prefill=False,
        gpu_memory_utilization=args.gpu_memory_utilization,
        limit_mm_per_prompt={"image": 5, "video": 0},
        mm_processor_cache_gb=0.5,
        attention_config={"backend": "FLASH_ATTN"},
        mm_processor_kwargs={"size": IMAGE_SIZE},
        gdn_prefill_backend="triton",
        safetensors_load_strategy="eager",
        async_scheduling=False,
    )
    try:
        uvicorn.run(
            create_app(engine, encoder, args.served_model_name, args.max_model_len),
            host=args.host,
            port=args.port,
            access_log=False,
        )
    finally:
        engine.llm_engine.engine_core.shutdown()


if __name__ == "__main__":
    main()
