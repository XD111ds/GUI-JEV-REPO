import math
import torch
from torch import nn
from torch.nn import functional as F

from .heads import PolicyHeads


class PointerHead(nn.Module):
    def __init__(self, hidden_size, width=512):
        super().__init__()
        self.query_norm = nn.LayerNorm(hidden_size)
        self.key_norm = nn.LayerNorm(hidden_size)
        self.query = nn.Linear(hidden_size, width, bias=False)
        self.key = nn.Linear(hidden_size, width, bias=False)
        self.scale = math.sqrt(width)

    def forward(self, query, keys, candidate_mask):
        with torch.autocast(device_type=query.device.type, enabled=False):

            def project(x, norm, linear):
                x = F.layer_norm(
                    x.float(), norm.normalized_shape, norm.weight.float(), norm.bias.float(), norm.eps
                )
                return F.linear(x, linear.weight.float())

            q = project(query, self.query_norm, self.query)
            k = project(keys, self.key_norm, self.key)
            scores = torch.bmm(q, k.transpose(1, 2)) / self.scale
            return scores.masked_fill(~candidate_mask[:, None], torch.finfo(scores.dtype).min)


class PointerPolicyHeads(PolicyHeads):
    def __init__(self, hidden_size, width=512, offset_bins=8, *, registry):
        super().__init__(hidden_size, width, registry=registry)
        self.pointer = PointerHead(hidden_size, width)
        self.offset_bins = offset_bins
        self.offset = nn.Sequential(
            nn.LayerNorm(2 * hidden_size),
            nn.Linear(2 * hidden_size, width),
            nn.GELU(),
            nn.Linear(width, offset_bins**2),
        )

    def offset_logits(self, queries, keys, patches):
        chosen = keys.gather(1, patches.clamp_min(0)[..., None].expand(-1, -1, keys.shape[-1]))
        return self.offset(torch.cat((queries, chosen), dim=-1))

    def forward(self, states, keys, candidate_mask, actions=None, target_patch=None):
        logits = super().forward(states, actions)
        queries = states[:, :4]
        logits["pointer"] = self.pointer(queries, keys, candidate_mask)
        predicted = logits["pointer"].argmax(-1)
        logits["offset"] = self.offset_logits(
            queries, keys, predicted if target_patch is None else target_patch
        )
        logits["decoded_offset"] = (
            (logits["offset"] if target_patch is None else self.offset_logits(queries, keys, predicted))
            if not self.training
            else logits["offset"]
        )
        return logits


def decode_pointer(patches, offsets, grids, merge_size=2, offset_bins=8):
    rows = (grids[:, 1] // merge_size)[:, None]
    cols = (grids[:, 2] // merge_size)[:, None]
    x = (patches % cols + (offsets % offset_bins + 0.5) / offset_bins) / cols
    y = (patches // cols + (offsets // offset_bins + 0.5) / offset_bins) / rows
    return (torch.stack((x, y), dim=-1) * 1000).round().long().clamp(0, 999)
