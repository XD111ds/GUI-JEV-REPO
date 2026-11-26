import weakref
import torch
from torch import nn
from vllm.model_executor.models.qwen3_5 import (
    Qwen3_5MoeForConditionalGeneration,
    Qwen3VLMultiModalProcessor,
    Qwen3_5MoeProcessingInfo,
    Qwen3VLDummyInputsBuilder,
)
from vllm.multimodal import MULTIMODAL_REGISTRY
from vllm.model_executor.layers.pooler import Pooler, PoolingParamsUpdate
from vllm.model_executor.layers.pooler.tokwise.methods import AllPool
from .pointer_heads import PointerPolicyHeads


class PointerPooler(Pooler):
    def __init__(self, heads, marker_ids, image_id):
        super().__init__()
        self._heads = weakref.ref(heads)
        self.marker_ids = marker_ids
        self.image_id = image_id
        self.all_pool = AllPool()

    def get_supported_tasks(self):
        return {"token_embed"}

    def get_pooling_updates(self, task):
        return PoolingParamsUpdate(requires_token_ids=True)

    def forward(self, hidden_states, pooling_metadata):
        result = []
        for hidden, tokens in zip(
            self.all_pool(hidden_states, pooling_metadata), pooling_metadata.get_prompt_token_ids()
        ):
            if hidden is None:
                result.append(None)
                continue
            if getattr(self, "_is_profile_run", False):
                positions = torch.arange(5, device=hidden.device).clamp_max(len(hidden) - 1)
                candidates = positions[:1]
            else:
                positions = []
                for marker in self.marker_ids:
                    where = (tokens == marker).nonzero().flatten()
                    if len(where) != 1:
                        raise ValueError("Expected exactly one of each GUI marker")
                    positions.append(where[0])
                positions = torch.stack(positions).to(hidden.device)
                all_image = (tokens == self.image_id).nonzero().flatten().to(hidden.device)
                if not len(all_image):
                    raise ValueError("Missing screenshot tokens")
                gaps = (all_image[1:] - all_image[:-1] != 1).nonzero().flatten()
                start = int(gaps[-1]) + 1 if len(gaps) else 0
                candidates = all_image[start:]
                if candidates[-1] >= positions.min():
                    raise ValueError("Screenshot must precede markers")
            states = hidden[positions].unsqueeze(0)
            keys = hidden[candidates].unsqueeze(0)
            logits = self._heads()(
                states, keys, torch.ones((1, len(candidates)), dtype=torch.bool, device=hidden.device)
            )
            packed = [logits["length"].flatten(), logits["action"].flatten()]
            packed.extend(logits[f].flatten() for f in self._heads().registry.values)
            packed.extend(
                [
                    logits["pointer"].argmax(-1).flatten().float(),
                    logits["decoded_offset"].argmax(-1).flatten().float(),
                    torch.tensor([len(candidates)], device=hidden.device, dtype=torch.float32),
                ]
            )
            result.append(torch.cat([v.float() for v in packed]).unsqueeze(0))
        return result


@MULTIMODAL_REGISTRY.register_processor(
    Qwen3VLMultiModalProcessor, info=Qwen3_5MoeProcessingInfo, dummy_inputs=Qwen3VLDummyInputsBuilder
)
class GuiJevPointerForPooling(Qwen3_5MoeForConditionalGeneration):
    is_pooling_model = True
    attn_type = "decoder"
    default_seq_pooling_type = "LAST"
    default_tok_pooling_type = "ALL"

    def __init__(self, *, vllm_config, prefix="model"):
        super().__init__(vllm_config=vllm_config, prefix=prefix)
        c = self.config.gui_contract
        s = c["pointer_settings"]
        self.marker_ids = c["marker_ids"]
        self.gui_heads = (
            PointerPolicyHeads(
                self.config.text_config.hidden_size,
                width=s["width"],
                offset_bins=s["offset_bins"],
                registry=c["head_registry"],
            )
            .to(dtype=vllm_config.model_config.dtype)
            .eval()
        )
        self.gui_markers = nn.Embedding(5, self.config.text_config.hidden_size).to(
            dtype=vllm_config.model_config.dtype
        )
        self.pooler = PointerPooler(self.gui_heads, self.marker_ids, self.config.image_token_id)

    def embed_input_ids(self, input_ids, multimodal_embeddings=None, *, is_multimodal=None):
        embeds = super().embed_input_ids(input_ids, multimodal_embeddings, is_multimodal=is_multimodal)
        for i, marker in enumerate(self.marker_ids):
            embeds = torch.where(
                input_ids.eq(marker)[..., None], self.gui_markers.weight[i].to(embeds.dtype), embeds
            )
        return embeds

    def forward(self, input_ids, positions, intermediate_tensors=None, inputs_embeds=None, **kwargs):
        if inputs_embeds is None and intermediate_tensors is None and input_ids is not None:
            inputs_embeds = self.embed_input_ids(input_ids)
        return super().forward(input_ids, positions, intermediate_tensors, inputs_embeds, **kwargs)
