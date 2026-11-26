# GUI-JEV: Grounded Action Selection for Fast GUI Automation

[![Inference](https://img.shields.io/badge/vLLM-GUI--JEV%20plugin-blue)](vllm/README.md)
[![Benchmark](https://img.shields.io/badge/OSWorld--JEV-129%20tasks-green)](benchmark/data/README.md)
[![Docker](https://img.shields.io/badge/GHCR-desktop%20v1.1.0-2496ED)](https://github.com/users/XD111ds/packages/container/package/osworld-jev-desktop)

Official [inference and evaluation code](infer-eval/) for **GUI-JEV** and the **OSWorld-JEV** desktop benchmark.

**Authors:** Shuai Dong, Ziyue Wang, Ji Zhao, et al.

**Affiliations:** Fudan University, Shanghai Innovation Institute, JD.com, et al.

---

## 📖 Abstract

Many desktop workflows, from organizing files to updating records, require no new text. Yet GUI agents often generate a reasoning trace before each interaction. **GUI-JEV** instead maps the instruction, interaction history, and current screenshot directly to a block of one to four executable actions. In a single pass through a Qwen3.5-35B-A3B backbone, action heads select the operations and their parameters, while a shared visual pointer locates each spatial target on the screen.

**OSWorld-JEV** tests this skill across 129 tasks in six workflow categories, checking both the changes the agent was asked to make and the state it was asked to preserve.

![GUI-JEV predicts an ordered action block and grounds its targets in the current screenshot.](assets/paper/architecture.png)

[OSWorld-JEV task overview](assets/paper/benchmark.png)

## 📢 News

- **[2026-11-23]** The [OSWorld-JEV desktop image](https://github.com/users/XD111ds/packages/container/package/osworld-jev-desktop) and companion application images support all 129 tasks, including the 15 GLPI, Odoo, and Planka workflows.

## 🛠️ Installation

```bash
git clone git@github.com:XD111ds/GUI-JEV.git
cd GUI-JEV
```

### 1. Install vLLM and the GUI-JEV plugin

Use Linux x86_64, Conda, and an NVIDIA GPU with a CUDA 12.8-compatible driver. The environment pins vLLM 0.19.1.

```bash
cd vllm
conda env create -f environment.yml
conda activate gui-jev-vllm
python -m pip install --no-build-isolation --no-deps .
cd ..
```

### 2. Pull the benchmark images

From the repository root on a Linux x86_64 host with local rootful Docker and Python 3.11, install the evaluator and pull the desktop and application images. For private GHCR access, first run `docker login ghcr.io -u YOUR_GITHUB_USERNAME` with a token that has `read:packages`.

```bash
python3.11 -m venv .venv-eval
.venv-eval/bin/python -m pip install -r benchmark/runtime/requirements.txt
.venv-eval/bin/python -B benchmark/runtime/prepare.py
```

To pull just the desktop image: `docker pull ghcr.io/xd111ds/osworld-jev-desktop:v1.1.0`.

## 🚀 Inference and Evaluation

### 1. Serve the model

Set `MODEL_DIR` to your merged GUI-JEV checkpoint.

```bash
conda activate gui-jev-vllm
export MODEL_DIR=/absolute/path/to/merged/GUI-JEV
export VLLM_PLUGINS=gui_jev_pointer
CUDA_VISIBLE_DEVICES=0 gui-jev-serve --model "$MODEL_DIR" \
  --served-model-name gui-jev --host 127.0.0.1 --port 8000
```

### 2. Try a screenshot

In another terminal at the repository root, try action prediction or visual grounding on your own screenshot:

```bash
python3 infer-eval/inference.py policy --policy-url http://127.0.0.1:8000 \
  --screen screenshot.png --instruction "Open the settings menu"
python3 infer-eval/inference.py ground --endpoint http://127.0.0.1:8000 --model gui-jev \
  --screen screenshot.png --instruction "Settings button"
```

### 3. Evaluate OSWorld-JEV

Run the [full 129-task manifest](benchmark/data/manifest.json). Each task is attempted once, with no retries.

```bash
.venv-eval/bin/python -B infer-eval/evaluate.py \
  --manifest benchmark/data/manifest.json --backend osworld_jev:open_episode \
  --policy-url http://127.0.0.1:8000
```

For a single task, append `--task business-flow/GL-M2`. To check the environment without a model, run `.venv-eval/bin/python -B infer-eval/validate_env.py --jobs 1`.

## 📝 Citation

```bibtex
@misc{dong2026guijev,
  title  = {{GUI-JEV}: Grounded Action Selection for Fast GUI Automation},
  author = {Dong, Shuai and Wang, Ziyue and Zhao, Ji and others},
  year   = {2026},
  note   = {Manuscript}
}
```

## 🙏 Acknowledgements

We thank [Qwen](https://github.com/QwenLM), [vLLM](https://github.com/vllm-project/vllm), [Flash Linear Attention](https://github.com/fla-org/flash-linear-attention), and [OSWorld](https://github.com/xlang-ai/OSWorld) for their contributions to this work.

## 📄 Third-party Licenses

[Plugin notices](vllm/THIRD_PARTY_NOTICES.md) · [Image licenses](benchmark/runtime/README.md#sources-and-notices) · [Benchmark media credits](benchmark/data/visual-edit/attribution.json)
