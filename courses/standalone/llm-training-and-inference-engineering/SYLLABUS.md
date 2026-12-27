# Syllabus

The 30 lessons follow a model from training through deployment and troubleshooting. Each lesson opens with a short objective. Each topic includes a quiz, a worked answer and practical tips.

## Models and representations

### 1. Model types, training and inference

Choose a **model type** and **inference mode** for a task, and explain when the weights change.

### 2. Tokenization and the context window

Trace **token IDs** from input to output and budget the **context window** for a reply.

### 3. Transformer layers and causal attention

Trace how **self-attention** and **feed-forward layers** give a token a context-dependent representation.

## Training and optimization

### 4. Training data, splits and prediction targets

Prepare independent **data splits** and assign valid **next-token targets** to each example.

### 5. From prediction loss to weight updates

Follow **cross-entropy loss** through **backpropagation** to an optimizer step.

### 6. Training memory and checkpoint recovery

Distinguish **activation checkpointing** and **mixed precision** from the **training checkpoints** needed for recovery.

### 7. Training throughput and stability

Use **token throughput**, batch wait times and **validation loss** to diagnose slow or unstable training.

### 8. Distributed training and model parallelism

Choose a **parallelism strategy** by identifying what must fit on each device and what must move between devices.

## Adaptation and evaluation

### 9. Prompting, fine-tuning and adapters

Choose between **prompting**, **fine-tuning** and **continued pretraining** for a specific failure.

### 10. Preference learning and distillation

Distinguish **preference learning** from **distillation** by the feedback available for training.

### 11. Model evaluation and selection

Compare a candidate model with a **baseline** using task-specific errors on **held-out examples**.

## Token generation and caching

### 12. Prefill and the KV cache

Trace **prefill** to the first output token and identify what the **KV cache** holds at that instant.

### 13. Autoregressive decoding and streaming

Predict how many **decode steps** a reply requires and when a **streaming** client can display it.

### 14. Long-context attention and memory

Separate **attention work**, memory traffic and **cache size** when comparing long-context designs.

### 15. KV cache paging, reuse and routing

Decide which **KV cache blocks** a request can reuse and whether fetching them saves time.

### 16. Token sampling and constrained generation

Choose a **decoding strategy** and identify which output constraints still require validation.

### 17. Speculative decoding and draft verification

Predict which tokens survive **speculative decoding** and when drafting can reduce latency.

## Hardware and performance

### 18. GPU memory, bandwidth and compute limits

Estimate a **GPU memory budget** and diagnose whether memory traffic or arithmetic limits a model step.

## Quantization

### 19. Quantization, rounding and clipping

Reconstruct a **quantized weight** and explain which distinctions rounding or clipping can erase.

### 20. Quantization targets, scale groups and calibration

Choose **what to quantize** and how to **calibrate** it for the intended workload.

### 21. Quantization methods and pruning

Choose a **quantization method** or **pruning** strategy and test its effect on critical outputs.

### 22. Low-precision formats and hardware support

Match a **number format** to the device and verify the effect on memory, latency and quality.

## Inference systems

### 23. Inference runtimes, kernels and serving engines

Trace a **checkpoint** through the **inference engine** to the kernels that run a request.

### 24. Batch scheduling and admission control

Use **continuous batching** and **chunked prefill** to protect active streams under load.

### 25. Replicas, model placement and disaggregated serving

Decide when to use **replication**, **model parallelism** or separate prefill and decode workers.

### 26. Inference latency, throughput and workload testing

Use **request traces** and **goodput** to compare serving configurations under realistic traffic.

### 27. Production capacity, rollouts and reliability

Plan **autoscaling**, failure recovery and a **canary rollout** against a measurable service target.

## Multimodal models

### 28. Vision-language models and retrieval

Trace how visual features and retrieved passages guide a **vision-language model** or a **text generator**.

### 29. Speech, image and video generation

Identify bottlenecks and choose quality checks for **speech synthesis**, transcription and **diffusion**.

## Case study

### 30. Diagnosing latency and quality regressions

Use a **controlled comparison** to isolate a serving regression and decide whether to keep the change.
