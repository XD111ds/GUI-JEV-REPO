import torch
from torch import nn
from types import SimpleNamespace


class PolicyHeads(nn.Module):
    def __init__(self, hidden_size, width=512, *, registry):
        super().__init__()
        self.registry = SimpleNamespace(values={k: v["values"] for k, v in registry["heads"].items()})
        self.project = nn.Sequential(nn.LayerNorm(hidden_size), nn.Linear(hidden_size, width), nn.GELU())
        self.length = nn.Linear(width, 4)
        self.action = nn.Linear(width, 13)
        self.action_condition = nn.Embedding(13, width)
        self.parameter_heads = nn.ModuleDict(
            {"field_" + f: nn.Linear(width, len(v)) for f, v in self.registry.values.items()}
        )

    def forward(self, states, actions=None):
        assert states.ndim == 3 and states.shape[1] == 5
        z = self.project(states)
        action = self.action(z[:, :4])
        length = self.length(z[:, 4])
        cond = action.argmax(-1) if actions is None else actions.clamp_min(0)
        parameters = z[:, :4] + self.action_condition(cond)
        return {
            "length": length,
            "action": action,
            **{f.removeprefix("field_"): h(parameters) for f, h in self.parameter_heads.items()},
        }
