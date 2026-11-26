import json
import os
from importlib.metadata import entry_points, version


def configure():
    allowed = os.environ.setdefault("VLLM_PLUGINS", "gui_jev_pointer").split(",")
    if "gui_jev_pointer" not in allowed:
        raise RuntimeError("Include gui_jev_pointer in VLLM_PLUGINS")
    os.environ["VLLM_WORKER_MULTIPROC_METHOD"] = "spawn"
    os.environ["VLLM_BATCH_INVARIANT"] = "1"


def check_registration():
    configure()
    if version("vllm") != "0.19.1":
        raise RuntimeError("GUI-JEV requires vLLM 0.19.1")
    entries = entry_points(group="vllm.general_plugins", name="gui_jev_pointer")
    if len(entries) != 1 or next(iter(entries)).value != "gui_jev_pointer.plugin:register":
        raise RuntimeError("Expected one installed GUI-JEV entry point; check the active Python environment")
    from vllm import ModelRegistry
    from vllm.plugins import load_general_plugins

    load_general_plugins()
    if "GuiJevPointerForPooling" not in ModelRegistry.get_supported_archs():
        raise RuntimeError("vLLM did not register the GUI-JEV architecture")


def main():
    check_registration()
    import torch

    print(
        json.dumps(
            {
                "plugin": version("gui-jev-pointer-vllm"),
                "vllm": version("vllm"),
                "torch": str(torch.__version__),
                "cuda_runtime": torch.version.cuda,
                "cuda_available": torch.cuda.is_available(),
                "architecture": "GuiJevPointerForPooling",
            }
        )
    )


if __name__ == "__main__":
    main()
