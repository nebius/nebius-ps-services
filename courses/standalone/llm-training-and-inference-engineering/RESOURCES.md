# Official references

## Model inputs and architecture

1. For the steps between text and IDs, read [Hugging Face on tokenizers](https://huggingface.co/learn/llm-course/chapter2/4).
2. For role markers and generation prompts, see [Hugging Face on chat templates](https://huggingface.co/docs/transformers/chat_templating).
3. For causal visibility, residual paths and attention heads, see [the original Transformer paper](https://proceedings.neurips.cc/paper/2017/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html) and [Hugging Face on transformer architectures](https://huggingface.co/learn/llm-course/chapter1/4).
4. For examples of rotary positions, local attention, shared key and value heads and expert routing, read the model documentation for [Llama](https://huggingface.co/docs/transformers/model_doc/llama), [Mistral](https://huggingface.co/docs/transformers/model_doc/mistral) and [Mixtral](https://huggingface.co/docs/transformers/model_doc/mixtral).

## Data, updates and distributed training

1. For repeated documents, see [NVIDIA NeMo Curator on deduplication](https://docs.nvidia.com/nemo/curator/latest/curate-text/process-data/deduplication/index.html). For example boundaries and padding, see [NVIDIA Megatron Bridge on packed sequences](https://docs.nvidia.com/nemo/megatron-bridge/latest/training/packed-sequences.html).
2. Follow next-token targets and weight updates in [Hugging Face on causal language modeling](https://huggingface.co/docs/transformers/tasks/language_modeling) and [PyTorch on optimization](https://docs.pytorch.org/tutorials/beginner/basics/optimization_tutorial.html).
3. Compare [PyTorch activation checkpointing](https://docs.pytorch.org/docs/stable/checkpoint.html) with [PyTorch on saving a training checkpoint](https://docs.pytorch.org/tutorials/beginner/saving_loading_models.html).
4. For input stalls and changing the size of updates, see [PyTorch data loading](https://docs.pytorch.org/docs/stable/data.html), [gradient clipping](https://docs.pytorch.org/docs/stable/generated/torch.nn.utils.clip_grad_norm_.html) and [Hugging Face training schedules](https://huggingface.co/docs/transformers/main_classes/optimizer_schedules).
5. For choices of what to split, see [NVIDIA Megatron Core parallelism](https://docs.nvidia.com/megatron-core/developer-guide/latest/user-guide/parallelism-guide.html), [PyTorch fully sharded data parallelism](https://docs.pytorch.org/tutorials/intermediate/FSDP_tutorial.html) and [NVIDIA collective communication](https://developer.nvidia.com/nccl).

## Adaptation and evaluation

1. Compare [Hugging Face supervised fine-tuning](https://huggingface.co/docs/trl/sft_trainer) with [low-rank adaptation](https://huggingface.co/docs/peft/developer_guides/lora).
2. Compare preference-pair training and reward-driven updates in [Hugging Face on DPO](https://huggingface.co/docs/trl/dpo_trainer) and [PPO](https://huggingface.co/docs/trl/main/en/ppo_trainer).
3. For teacher probabilities and the student objective, see [PyTorch on knowledge distillation](https://docs.pytorch.org/tutorials/beginner/knowledge_distillation_tutorial.html).
4. For tokenization and context effects on language model scores, see [Hugging Face on perplexity](https://huggingface.co/docs/transformers/perplexity).

## Prompt processing, attention and token choice

1. Follow the cache through successive model calls in [Hugging Face on caching](https://huggingface.co/docs/transformers/cache_explanation) and [NVIDIA on inference phases](https://developer.nvidia.com/blog/mastering-llm-techniques-inference-optimization/).
2. Compare [FlashAttention](https://huggingface.co/docs/text-generation-inference/conceptual/flash_attention), [paged attention](https://huggingface.co/docs/text-generation-inference/conceptual/paged_attention), [prefix block reuse in vLLM](https://docs.vllm.ai/en/stable/design/v1/prefix_caching.html) and [cache storage options in Transformers](https://huggingface.co/docs/transformers/kv_cache).
3. For token selection and output constraints, see [Hugging Face generation strategies](https://huggingface.co/docs/transformers/generation_strategies), [generation parameters](https://huggingface.co/docs/transformers/main_classes/text_generation) and [vLLM structured outputs](https://docs.vllm.ai/en/latest/features/structured_outputs/).
4. For proposed tokens and target verification, compare [vLLM speculative decoding](https://docs.vllm.ai/en/stable/features/spec_decode/), [Medusa](https://github.com/FasterDecoding/Medusa), [the EAGLE method](https://arxiv.org/abs/2401.15077) and [lookahead decoding](https://www.lmsys.org/blog/2023-11-21-lookahead-decoding).

## Hardware and quantization

1. For the distinction between capacity, transfers and arithmetic, see [NVIDIA GPU performance fundamentals](https://docs.nvidia.com/deeplearning/performance/dl-performance-gpu-background/index.html) and [NVIDIA GPU partitioning](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/introduction.html).
2. For codes, scaling, calibration and granularity, see [Hugging Face quantization concepts](https://huggingface.co/docs/transformers/quantization/concept_guide).
3. Compare [AWQ](https://huggingface.co/docs/transformers/quantization/awq), [GPTQ](https://huggingface.co/docs/transformers/quantization/gptq) and [SmoothQuant](https://github.com/mit-han-lab/smoothquant). For rounding during learning, see [PyTorch on quantization-aware training](https://pytorch.org/blog/quantization-aware-training/).
4. For range and precision choices, read [the FP8 format proposal](https://arxiv.org/abs/2209.05433) and [NVIDIA on NVFP4 and MXFP4](https://developer.nvidia.com/blog/introducing-nvfp4-for-efficient-and-accurate-low-precision-inference/).
5. For the frozen weights in adapter training, see [Hugging Face on NF4 and QLoRA](https://huggingface.co/docs/transformers/quantization/bitsandbytes).

## Execution, scheduling and operations

1. Compare the information saved in [Safetensors](https://huggingface.co/docs/safetensors/index), [GGUF](https://huggingface.co/docs/transformers/en/gguf) and [ONNX](https://onnx.ai/onnx/intro/concepts.html).
2. For optimized implementations, see [NVIDIA cuBLAS](https://developer.nvidia.com/cublas), [cuDNN](https://developer.nvidia.com/cudnn) and [TensorRT on fusion and graph capture](https://docs.nvidia.com/deeplearning/tensorrt/latest/performance/best-practices.html).
3. For serving engines and scheduling, see [SGLang](https://docs.sglang.ai/), [vLLM on chunked prefill](https://docs.vllm.ai/en/stable/configuration/optimization/) and [NVIDIA Dynamo on disaggregated serving](https://docs.nvidia.com/dynamo/v1.2.1/user-guides/disaggregated-serving).
4. For timing boundaries, capacity signals and idle workers, see [NVIDIA inference benchmark metrics](https://docs.nvidia.com/nim/benchmarking/llm/latest/metrics.html), [Dynamo capacity planning](https://docs.nvidia.com/dynamo/v1.5.0/knowledge-base/modular-components/planner/overview) and [Knative on scaling to zero](https://knative.dev/docs/serving/autoscaling/scale-to-zero/).
5. For transport semantics and deployment revisions, see [MDN on server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events), [WebSockets](https://developer.mozilla.org/en-US/docs/Web/API/WebSockets_API), [gRPC streaming](https://grpc.io/docs/what-is-grpc/core-concepts/) and [Kubernetes Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/).

## Multimodal systems and retrieval

1. For visual features and sampled video frames, see [Hugging Face on LLaVA](https://huggingface.co/docs/transformers/en/model_doc/llava) and [video-to-text models](https://huggingface.co/docs/transformers/tasks/video_text_to_text).
2. For comparing passage representations, see [Sentence Transformers on semantic similarity](https://www.sbert.net/docs/sentence_transformer/usage/semantic_textual_similarity.html).
3. Compare [Whisper speech recognition](https://huggingface.co/docs/transformers/en/model_doc/whisper), [NVIDIA speaker diarization](https://docs.nvidia.com/nemo/labs-voice-agent/about/core-concepts/speech-pipeline/speaker-diarization) and [SpeechT5 synthesis](https://huggingface.co/docs/transformers/en/model_doc/speecht5).
4. For image and video denoising, see [Hugging Face on diffusion pipelines](https://huggingface.co/docs/diffusers/en/using-diffusers/write_own_pipeline) and [the HunyuanVideo pipeline](https://huggingface.co/docs/diffusers/api/pipelines/hunyuan_video).
