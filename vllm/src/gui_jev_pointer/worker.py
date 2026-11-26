from vllm.v1.worker.gpu_worker import Worker


class PointerWorker(Worker):
    def load_model(self, *args, **kwargs):
        from .fla_zero.chunk import chunk_gated_delta_rule
        from vllm.model_executor.layers.mamba import gdn_linear_attn

        gdn_linear_attn.fla_chunk_gated_delta_rule = chunk_gated_delta_rule
        from concurrent.futures import ThreadPoolExecutor
        from safetensors.torch import load
        from vllm.model_executor.model_loader import default_loader, weight_utils

        original_iterator = default_loader.safetensors_weights_iterator

        def prefetched(files, use_tqdm, safetensors_load_strategy=None, local_expert_ids=None):
            if safetensors_load_strategy != "eager":
                yield from original_iterator(files, use_tqdm, safetensors_load_strategy, local_expert_ids)
                return

            def read(path):
                with open(path, "rb") as stream:
                    return load(stream.read())

            files = sorted(files)
            pending = {}
            with ThreadPoolExecutor(max_workers=4) as pool:
                for i, path in enumerate(files[:4]):
                    pending[i] = pool.submit(read, path)
                for i, path in enumerate(files):
                    tensors = pending.pop(i).result()
                    if i + 4 < len(files):
                        pending[i + 4] = pool.submit(read, files[i + 4])
                    for name in list(tensors):
                        tensor = tensors.pop(name)
                        if not weight_utils.should_skip_weight(name, local_expert_ids):
                            yield name, tensor

        default_loader.safetensors_weights_iterator = prefetched
        try:
            result = super().load_model(*args, **kwargs)
        finally:
            default_loader.safetensors_weights_iterator = original_iterator
        runner = self.model_runner
        original = runner._dummy_pooler_run_task

        def profile(hidden_states, task):
            pooler = runner.get_model().pooler
            pooler._is_profile_run = True
            try:
                return original(hidden_states, task)
            finally:
                pooler._is_profile_run = False

        runner._dummy_pooler_run_task = profile
        return result
