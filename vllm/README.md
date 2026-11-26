# GUI-JEV vLLM 插件

这个插件在 vLLM 0.19.1 上加载 GUI-JEV 权重，提供桌面动作预测和截图定位。

## 安装

在本 README 所在目录执行。环境针对 **Linux x86_64、Python 3.12.13**；推理使用 NVIDIA GPU。参考配置为 H200、驱动 580.95.05、单卡 BF16。每个进程加载一份完整模型（TP=1）；权重约 65.4 GiB，运行还需要视觉编码、上下文和工作区显存。

```bash
conda env create -f environment.yml
conda activate gui-jev-vllm
python -m pip install --no-build-isolation --no-deps .
python -m pip check
gui-jev-check
```

[environment.yml](environment.yml) 固定 Conda 侧的 Python 和打包工具；[requirements.txt](requirements.txt) 是推理环境的 Python 包版本锁，包括 vLLM 0.19.1、PyTorch 2.10.0+cu128、Transformers 5.15.1 和 Triton 3.6.0。Torch 使用带 SHA-256 校验的官方 CUDA 12.8 wheel；不要替换成 CPU wheel，也不需要另装 flash-linear-attention。宿主机 NVIDIA 驱动不由 Conda 安装。

如果已有匹配的 Conda 环境，激活后从 `python -m pip install --no-build-isolation --no-deps .` 开始即可。`gui-jev-check` 通过 vLLM 自身的插件发现机制检查架构注册，并打印 CUDA 可用性；它不加载权重，不能代替 GPU 推理测试。

## 启动

将 `MODEL_DIR` 指向合并后的 GUI-JEV 模型目录。该目录应包含 `config.json`、`gui_contract.json`、tokenizer/processor、safetensors 索引和全部权重分片；原始 Qwen 基座权重不能替代。

```bash
export MODEL_DIR=/path/to/GUI-JEV
export CUDA_VISIBLE_DEVICES=0
export VLLM_PLUGINS=gui_jev_pointer
gui-jev-serve --model "$MODEL_DIR" --served-model-name gui-jev --port 8000
```

服务默认绑定 `127.0.0.1`。使用 `gui-jev-serve`，而不是普通的 `vllm serve`：GUI-JEV 使用 pooling runner、专用 worker 和结构化预测头，不走文本生成。

| 接口 | 用途 |
| --- | --- |
| `GET /health` | 检查引擎和当前动作模式 |
| `POST /predict` | 输入任务、当前截图和可选历史，输出最多四个有序动作，坐标范围为 0–999 |
| `POST /v1/chat/completions` | 单张截图 + 元素描述，返回点击坐标；仅支持定位，不是通用聊天接口 |

在另一个终端，从本目录用自己的截图验证两个入口：

```bash
curl -fsS http://127.0.0.1:8000/health
python ../infer-eval/inference.py policy --policy-url http://127.0.0.1:8000 \
  --screen screenshot.png --instruction "Open the settings menu"
python ../infer-eval/inference.py ground --endpoint http://127.0.0.1:8000 --model gui-jev \
  --screen screenshot.png --instruction "Settings button"
```

两个入口共享一个模型实例。桌面评测默认使用 `type_free`：使用 checkpoint 校验过的提示词，在四个动作槽都屏蔽 TYPE，不调用 writer。定位使用独立的 grounding 提示词和第一个指针槽，不携带动作历史。若自行开发允许输入文字的客户端，可显式指定 `--policy-mode type_allowed`；插件只预测 TYPE 动作，不生成文字内容。

## 插件如何加载

[pyproject.toml](pyproject.toml) 在 `vllm.general_plugins` 下声明 `gui_jev_pointer`。vLLM 调用 [register()](src/gui_jev_pointer/plugin.py) 注册 `GuiJevPointerForPooling`，随后按模型配置加载动作头、视觉指针和偏移预测头。[PointerWorker](src/gui_jev_pointer/worker.py) 在 worker 进程中接入修正过的 Gated DeltaNet 预填充内核，并对权重分片做有界预取。正常安装后不需要设置 `PYTHONPATH` 或手工复制插件元数据。

第三方内核来源、修改和许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
