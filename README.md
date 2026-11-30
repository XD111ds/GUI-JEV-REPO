# GUI-JEV: Grounded Action Selection for Fast GUI Automation

[![arXiv](https://img.shields.io/badge/arXiv-2611.35786-b31b1b.svg)](https://arxiv.org/abs/2611.35786)
[![Hugging Face](https://img.shields.io/badge/🤗%20Hugging%20Face-Paper-FFD21E)](https://huggingface.co/papers/2611.35786)
[![Inference](https://img.shields.io/badge/vLLM-GUI--JEV%20plugin-blue)](vllm/README.md)
[![Benchmark](https://img.shields.io/badge/OSWorld--JEV-129%20tasks-green)](benchmark/data/README.md)
[![Docker](https://img.shields.io/badge/GHCR-desktop%20v1.1.0-2496ED)](https://github.com/users/XD111ds/packages/container/package/osworld-jev-desktop)
[![GitHub Stars](https://img.shields.io/github/stars/XD111ds/GUI-JEV?style=social)](https://github.com/XD111ds/GUI-JEV)

Official implementation of **GUI-JEV: Grounded Action Selection for Fast GUI Automation**, including the [inference and evaluation code](infer-eval/), [vLLM plugin](vllm/), and **OSWorld-JEV** desktop benchmark.

**Authors:** Shuai Dong, Ziyue Wang, Ji Zhao, Yongfu Zhu, Wenzheng Chang, Caoyuan Ma, Haiyuan Wan, Taiqiang Wu, Xuehui Wang, Kanghui Tian, Xiangnan Wu, Congcong Wang, Kaiwen Tuo, Hongrui Wu, Siyuan Wang, Wenqi Shao, Zhongyu Wei, Jiaqi Wang.

**Affiliations:** Fudan University, Shanghai Innovation Institute, JD.com, et al.

**[📄 Paper](https://arxiv.org/abs/2611.35786) | [📑 PDF](https://arxiv.org/pdf/2611.35786) | [🤗 Hugging Face Paper](https://huggingface.co/papers/2611.35786) | [📚 Benchmark](benchmark/data/) | [🚀 Inference](infer-eval/)**

---

> **Think less in tokens, act faster on screens.**
>
> GUI-JEV predicts up to four ordered, executable GUI actions in a single forward pass, without generating explicit reasoning traces.

## 🔥 Highlights

- ⚡ **Single-Pass Action Selection.** Directly predict executable action blocks in one multimodal forward pass, without autoregressively generating reasoning traces or action sequences.

- 🎯 **Native Visual Grounding.** Achieve precise screenshot-based localization through a shared visual pointer and an 8×8 within-patch offset refinement mechanism, without relying on DOM indices or predefined target candidates.

- 🚀 **Fast GUI Automation.** Achieve **48.84%** task completion on OSWorld-JEV at only **1.65 seconds per step**, outperforming Qwen-CUA by **5.44 percentage points** with a **4.30× relative speedup**.

- 🏆 **Leading Grounding Performance.** Achieve **97.72** on ScreenSpot-v2 and **79.95** on ScreenSpot-Pro, outperforming all evaluated models on both benchmarks.

- 🧠 **Parameter-Efficient Backbone.** Built upon Qwen3.5-35B-A3B, with **35B total parameters and only 3B active parameters**.

- 🔄 **Replay-Verified Data Flywheel.** Learn from approximately 100K replay-verified type-free training examples, supported by native task evaluation and exact trajectory replay.

- 📚 **OSWorld-JEV Benchmark.** Introduce 129 execution-verified tasks covering six categories of everyday desktop workflows.

- ✍️ **Decoupled Text Generation.** Extend the same action-selection policy to general computer-use tasks through an on-demand writer, achieving **62.33%** on OSWorld-Verified.

---

## 📢 News

- **[2026-11-26]** 🎉 Our paper, [GUI-JEV: Grounded Action Selection for Fast GUI Automation](https://arxiv.org/abs/2611.35786), is now available on arXiv!
- **[2026-11-23]** 🚀 The [OSWorld-JEV desktop image](https://github.com/users/XD111ds/packages/container/package/osworld-jev-desktop) and companion application images support all 129 tasks, including the 15 GLPI, Odoo, and Planka workflows.

## 📖 Abstract

Everyday type-free workflows, such as organizing files, comparing products, adjusting settings, and updating business records, require interface understanding, progress tracking, and constraint-aware decisions. Existing GUI agents often rely on explicit reasoning traces before each interaction, introducing substantial decoding latency. However, many GUI workflows can be completed through structured operations such as clicking, scrolling, dragging, and pressing keyboard shortcuts, without generating new text. We introduce **GUI-JEV**, a screenshot-based GUI action-selection framework that transforms structured GUI control into single-pass grounded decision-making. Given a task instruction, interaction history, and the current screenshot, GUI-JEV directly predicts an ordered block of one to four executable actions in a single multimodal forward pass. Specialized prediction heads select action types and finite parameters, while a shared visual pointer and within-patch offset refinement mechanism provide precise spatial grounding. To support reliable type-free control, we develop a replay-verified data flywheel that validates demonstrations through both native task evaluation and exact replay on freshly initialized desktops. We further introduce **OSWorld-JEV**, a benchmark containing 129 execution-verified tasks across six categories of everyday type-free workflows. Built upon a 35B-total, 3B-active backbone, GUI-JEV achieves strong visual grounding performance and low-latency GUI automation. It reaches 48.84% task completion on OSWorld-JEV at 1.65 seconds per step, exceeding Qwen-CUA by 5.44 percentage points with a 4.30× relative speedup. By composing the same action-selection policy with an on-demand writer, GUI-JEV also achieves 62.33% task completion on OSWorld-Verified.

## 🧩 Method

### GUI-JEV Architecture

![GUI-JEV predicts an ordered action block and grounds its targets in the current screenshot.](assets/paper/architecture.png)

GUI-JEV separates grounded action selection from autoregressive text generation.

Unlike conventional GUI agents that generate reasoning traces and textual action representations before execution, GUI-JEV directly predicts structured actions from shared multimodal backbone states.

The framework consists of three core components:

#### 1. Single-Pass Structured Action Prediction

GUI-JEV introduces four learned action slots and a length prediction head to jointly predict an ordered action block.

Each forward pass predicts:

- The number of active actions, ranging from one to four.
- Action types from a vocabulary of 13 operations.
- Action-specific parameters, including mouse buttons, keyboard shortcuts, and scroll amounts.
- Spatial coordinates for actions that require visual grounding.

All active actions share the same pre-block observation and are executed sequentially before the next observation update.

This design eliminates autoregressive action decoding and allows multiple actions to share a single backbone forward pass.

#### 2. Native Visual Grounding

GUI-JEV directly grounds spatial actions in the current screenshot through a two-stage localization mechanism:

- **Shared Visual Pointer:** Selects the target visual patch from screenshot features.
- **Within-Patch Offset Refinement:** Predicts a fine-grained spatial offset using an 8×8 subcell grid.

The predicted patch and offset are converted into executable screen coordinates.

Unlike DOM-based approaches, GUI-JEV does not require predefined interface elements or external target candidates.

#### 3. Replay-Verified Data Flywheel

We develop a data flywheel to collect reliable and reproducible demonstrations for type-free GUI automation.

The pipeline consists of:

1. Controlled task construction.
2. Teacher-supervisor guided trajectory collection.
3. Native task completion evaluation.
4. Exact action replay on freshly initialized desktops.
5. Structured supervision conversion.
6. Outcome and coverage feedback for subsequent data collection.

Only trajectories that pass both native evaluation and exact replay verification are accepted.

Our final training stage incorporates approximately **100K replay-verified type-free training examples**, together with general GUI interaction and visual grounding data.

### Three-Stage Training

GUI-JEV progressively develops grounding, interaction, and type-free execution capabilities through three training stages:

| Stage | Training Objective | Training Data |
| :--- | :--- | :--- |
| Stage 1 | Visual Grounding | Approximately 2M screenshot-based grounding examples |
| Stage 2 | General GUI Control | ProCUA interaction data and grounding replay |
| Stage 3 | Type-Free Adaptation | Approximately 100K replay-verified type-free examples, general interaction replay, and grounding replay |

All three stages share the same structured action-prediction architecture.

## 📊 Experimental Results

### Overall Performance

GUI-JEV achieves strong results across five GUI grounding and computer-use benchmarks while maintaining low inference latency.

| Model | ScreenSpot-v2 ↑ | ScreenSpot-Pro ↑ | OSWorld-G ↑ | OSWorld-Verified ↑ | OSWorld-JEV ↑ |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Qwen3.8-Max (2.4T) | 92.77 | 73.43 | **77.48** | **77.84** | **78.29** |
| Qwen3.8-27B | 96.23 | 74.89 | 66.84 | 60.11 | 53.50 |
| Qwen3.5-397B | 94.50 | 69.26 | 69.50 | 49.31 | 28.70 |
| GUI-Owl-1.5-32B | 95.05 | 71.28 | 65.72 | 52.91 | 9.30 |
| MAI-Gym-9B | 89.47 | 31.12 | 43.62 | 48.75 | 0.80 |
| Qwen-CUA (397B-A17B) | 73.98 | 42.19 | 65.07 | 63.40 | 43.40 |
| Qwen3.5-35B-A3B (Base) | 95.20 | 67.40 | 64.50 | 39.10 | 19.40 |
| **GUI-JEV (35B-A3B)** | **97.72** | **79.95** | 75.58 | 62.33 | 48.84 |

> On OSWorld-JEV, GUI-JEV operates entirely in type-free mode, with the TYPE action disabled and no external writer calls. Non-Jev baselines are allowed to use TYPE. On OSWorld-Verified, GUI-JEV uses an on-demand writer for text payloads while retaining control over all action decisions and their execution order.

### ⚡ Inference Efficiency

| Benchmark | GUI-JEV Score ↑ | Reported Time ↓ |
| :--- | ---: | ---: |
| ScreenSpot-v2 | **97.72** | 0.417 s |
| ScreenSpot-Pro | **79.95** | 0.492 s |
| OSWorld-G | **75.58** | 0.264 s |
| OSWorld-Verified | **62.33** | 2.61 s |
| OSWorld-JEV | **48.84** | **1.65 s/step** |

Timing statistics follow the corresponding benchmark-specific evaluation protocols reported in the paper.

**Key comparisons:**

- **ScreenSpot-v2:** +4.95 points over Qwen3.8-Max, and 4.65× relative speedup over Qwen3.8-27B.
- **ScreenSpot-Pro:** +6.52 points over Qwen3.8-Max, and 5.96× relative speedup over Qwen3.8-27B.
- **OSWorld-G:** +9.86 points over GUI-Owl-1.5-32B with a 10.27× relative speedup.
- **OSWorld-JEV:** +5.44 percentage points over Qwen-CUA with a 4.30× relative speedup.
- **OSWorld-Verified:** Comparable task completion to Qwen-CUA (62.33 vs. 63.40), with a 2.72× relative speedup.

### Training Stage Analysis

| Checkpoint | ScreenSpot-v2 | ScreenSpot-Pro | OSWorld-G | OSWorld-Verified | OSWorld-JEV |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Stage 1: Grounding | 94.65 | 57.24 | 68.26 | — | — |
| Stage 2: General GUI Control | 97.56 | 75.77 | 72.16 | 61.22 | — |
| Stage 3: Type-Free Adaptation | **97.72** | **79.95** | **75.58** | **62.33** | **48.84** |

The final type-free adaptation stage improves not only type-free action selection, but also visual grounding and general GUI control.

For detailed experimental settings, comparisons, and analyses, please refer to our [paper](https://arxiv.org/pdf/2611.35786).

## 🌍 OSWorld-JEV Benchmark

**OSWorld-JEV** evaluates grounded action selection and constraint-aware execution across 129 everyday desktop tasks.

Unlike general-purpose computer-use benchmarks, OSWorld-JEV focuses on workflows that can be completed entirely through GUI operations without typing new text.

![OSWorld-JEV task overview](assets/paper/benchmark.png)

### Task Categories

| Category | Description | # Tasks |
| :--- | :--- | ---: |
| 🛒 Shopping | Constraint-based product filtering, comparison, and selection | 18 |
| 📁 File & Information Management | Organizing existing files and correspondence | 28 |
| 📊 Office Editing | Selective editing of spreadsheets, documents, and presentations | 23 |
| 🎨 Visual Editing | Image and video manipulation using existing assets | 12 |
| ⚙️ Configuration & Settings | Updating persistent preferences and permission rules | 33 |
| 💼 Business Workflows | Rule-governed record updates in GLPI, Odoo, and Planka | 15 |
| **Total** | | **129** |

### Benchmark Features

- **Execution-Verified Tasks:** Every task has a verified type-free GUI solution.
- **Native Evaluation:** Success is determined by the resulting application state or saved artifacts.
- **Constraint-Aware Execution:** Agents must complete the requested changes while preserving unrelated content and protected state.
- **Real Desktop Environments:** Tasks are executed in desktop and application environments distributed through container images.
- **Reproducible Evaluation:** Task manifests, initial assets, and native evaluators support repeatable experiments.
- **Type-Free Control:** Tasks can be completed without the TYPE action, while allowing native keyboard shortcuts and GUI-based copying and pasting of existing content.

### Category-Level Results

| Category | GUI-JEV Completion Rate |
| :--- | ---: |
| Shopping | 77.78% |
| File & Information Management | 67.86% |
| Office Editing | 21.74% |
| Visual Editing | 0.00% |
| Configuration & Settings | 51.52% |
| Business Workflows | 53.33% |
| **Overall** | **48.84%** |

Notably, GUI-JEV achieves the highest shopping task completion rate among the evaluated models, surpassing Qwen3.8-Max (72.22%) despite having approximately 69× fewer total parameters.

For more details, please refer to:

- [Benchmark Documentation](benchmark/data/README.md)
- [Full Task Manifest](benchmark/data/manifest.json)
- [Benchmark Runtime](benchmark/runtime/README.md)
- [Desktop Docker Image](https://github.com/users/XD111ds/packages/container/package/osworld-jev-desktop)

## 📂 Repository Structure

```text
GUI-JEV/
├── assets/
│   └── paper/                  # Paper figures
├── vllm/                       # GUI-JEV vLLM inference plugin
│   ├── README.md
│   └── environment.yml
├── infer-eval/                 # Inference and evaluation scripts
│   ├── inference.py
│   ├── evaluate.py
│   └── validate_env.py
└── benchmark/
    ├── data/                   # OSWorld-JEV tasks and assets
    │   ├── README.md
    │   └── manifest.json
    └── runtime/                # Desktop evaluation runtime
        ├── README.md
        ├── requirements.txt
        └── prepare.py
```

## 🛠️ Installation

Clone the repository:

```bash
git clone git@github.com:XD111ds/GUI-JEV.git
cd GUI-JEV
```

Alternatively, clone via HTTPS:

```bash
git clone https://github.com/XD111ds/GUI-JEV.git
cd GUI-JEV
```

### 1. Install vLLM and the GUI-JEV Plugin

Use Linux x86_64, Conda, and an NVIDIA GPU with a CUDA 12.8-compatible driver. The environment pins vLLM 0.19.1.

```bash
cd vllm
conda env create -f environment.yml
conda activate gui-jev-vllm
python -m pip install --no-build-isolation --no-deps .
cd ..
```

For additional implementation details, see the [vLLM plugin documentation](vllm/README.md).

### 2. Pull the Benchmark Images

From the repository root on a Linux x86_64 host with local rootful Docker and Python 3.11, install the evaluator and pull the desktop and application images.

For private GHCR access, first authenticate with a GitHub token that has `read:packages` permission:

```bash
docker login ghcr.io -u YOUR_GITHUB_USERNAME
```

Prepare the evaluation environment:

```bash
python3.11 -m venv .venv-eval
.venv-eval/bin/python -m pip install -r benchmark/runtime/requirements.txt
.venv-eval/bin/python -B benchmark/runtime/prepare.py
```

To pull only the desktop image:

```bash
docker pull ghcr.io/xd111ds/osworld-jev-desktop:v1.1.0
```

See the [benchmark runtime documentation](benchmark/runtime/README.md) for additional environment configuration.

## 🚀 Inference and Evaluation

### 1. Serve the Model

Set `MODEL_DIR` to the absolute path of your merged GUI-JEV checkpoint.

```bash
conda activate gui-jev-vllm

export MODEL_DIR=/absolute/path/to/merged/GUI-JEV
export VLLM_PLUGINS=gui_jev_pointer

CUDA_VISIBLE_DEVICES=0 gui-jev-serve --model "$MODEL_DIR" \
  --served-model-name gui-jev \
  --host 127.0.0.1 \
  --port 8000
```

### 2. Try GUI Action Prediction

In another terminal at the repository root, run GUI action prediction on your own screenshot:

```bash
python3 infer-eval/inference.py policy \
  --policy-url http://127.0.0.1:8000 \
  --screen screenshot.png \
  --instruction "Open the settings menu"
```

GUI-JEV predicts a structured action block conditioned on the instruction and screenshot.

### 3. Try Visual Grounding

GUI-JEV can also be used for screenshot-based visual grounding:

```bash
python3 infer-eval/inference.py ground \
  --endpoint http://127.0.0.1:8000 \
  --model gui-jev \
  --screen screenshot.png \
  --instruction "Settings button"
```

The model directly predicts the spatial location of the requested interface element.

### 4. Evaluate OSWorld-JEV

Run the [full 129-task manifest](benchmark/data/manifest.json).

Each task is attempted once, with no retries.

```bash
.venv-eval/bin/python -B infer-eval/evaluate.py \
  --manifest benchmark/data/manifest.json \
  --backend osworld_jev:open_episode \
  --policy-url http://127.0.0.1:8000
```

### 5. Evaluate a Single Task

To evaluate an individual task, specify its task ID:

```bash
.venv-eval/bin/python -B infer-eval/evaluate.py \
  --manifest benchmark/data/manifest.json \
  --backend osworld_jev:open_episode \
  --policy-url http://127.0.0.1:8000 \
  --task business-flow/GL-M2
```

### 6. Validate the Evaluation Environment

To verify the benchmark environment without running a model:

```bash
.venv-eval/bin/python -B infer-eval/validate_env.py --jobs 1
```

## 💡 Why GUI-JEV?

Conventional GUI agents often follow an autoregressive decision-making pipeline:

```text
Screenshot + Instruction + History
                ↓
      Generate Reasoning Tokens
                ↓
       Generate Action Tokens
                ↓
           Parse Action
                ↓
          Execute Action
```

GUI-JEV instead uses a single-pass structured action-selection pipeline:

```text
Screenshot + Instruction + History
                ↓
    One Multimodal Forward Pass
                ↓
    Structured Action Prediction
     ├── Action Block Length
     ├── Action Types
     ├── Action Parameters
     └── Visual Grounding
                ↓
    Execute 1–4 Ordered Actions
                ↓
       Observe and Continue
```

By separating action selection from text generation, GUI-JEV avoids unnecessary autoregressive decoding during structured GUI interactions.

When text generation is genuinely required, an on-demand writer supplies the text payload, while GUI-JEV continues to determine what actions to take and in what order.

We believe this separation provides a promising direction for building responsive and practical computer-use agents.

## 📝 Citation

If you find GUI-JEV or OSWorld-JEV useful in your research, please consider citing our paper:

```bibtex
@misc{dong2026guijev,
  title         = {{GUI-JEV}: Grounded Action Selection for Fast GUI Automation},
  author        = {Dong, Shuai and Wang, Ziyue and Zhao, Ji and
                   Zhu, Yongfu and Chang, Wenzheng and Ma, Caoyuan and
                   Wan, Haiyuan and Wu, Taiqiang and Wang, Xuehui and
                   Tian, Kanghui and Wu, Xiangnan and Wang, Congcong and
                   Tuo, Kaiwen and Wu, Hongrui and Wang, Siyuan and
                   Shao, Wenqi and Wei, Zhongyu and Wang, Jiaqi},
  year          = {2026},
  eprint        = {2611.35786},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CV},
  url           = {https://arxiv.org/abs/2611.35786}
}
```

## 🙏 Acknowledgements

We thank the following projects and their communities for their contributions to this work:

- [Qwen](https://github.com/QwenLM)
- [vLLM](https://github.com/vllm-project/vllm)
- [Flash Linear Attention](https://github.com/fla-org/flash-linear-attention)
- [OSWorld](https://github.com/xlang-ai/OSWorld)

We also thank the broader open-source community for advancing multimodal learning, GUI grounding, and computer-use agents.

## 📄 Third-Party Licenses

Please refer to the following documentation for third-party licenses, notices, and media attributions:

- [Plugin Notices](vllm/THIRD_PARTY_NOTICES.md)
- [Image Licenses](benchmark/runtime/README.md#sources-and-notices)
- [Benchmark Media Credits](benchmark/data/visual-edit/attribution.json)

## 🤝 Contact and Contributions

We welcome questions, discussions, bug reports, and contributions!

- 🐛 Report issues via [GitHub Issues](https://github.com/XD111ds/GUI-JEV/issues).
- 💬 Discuss the paper on [Hugging Face](https://huggingface.co/papers/2611.35786).
- ⭐ If you find this project useful, please consider giving us a star!

---

<p align="center">
  <b>GUI-JEV — Grounded Decisions, Faster Actions.</b>
</p>

<p align="center">
  From autoregressive reasoning to single-pass grounded GUI control.
</p>

<p align="center">
  <a href="https://arxiv.org/abs/2611.35786">Paper</a> •
  <a href="https://huggingface.co/papers/2611.35786">Hugging Face</a> •
  <a href="https://github.com/XD111ds/GUI-JEV">GitHub</a>
</p>
