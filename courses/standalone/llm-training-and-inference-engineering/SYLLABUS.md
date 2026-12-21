# Syllabus

Follow the subjects in order on a first reading. The readiness questions in the textbook let an experienced reader enter at any familiar subject. The objective beside each lesson is its completion check.

## The model and its input

### 1. What changes when a model learns?

Tell a change to the model apart from a change to the text it is reading.

### 2. How text becomes an ordered input

Trace a short message from visible text to the first numbers a model processes.

### 3. How a word acquires context

Explain how two occurrences of the same token can acquire different meanings inside a decoder.

## How training works

### 4. How documents become training examples

Prepare a small collection for next-token learning and identify a misleading evaluation split.

### 5. A prediction becomes a weight update

Follow one training step and distinguish its feedback signal from the actual change to the weights.

### 6. What a training run needs to remember

Choose a memory-saving method and explain what must be saved to resume a run.

### 7. Reading the progress of a training run

Use observations from a run to tell a slow input pipeline apart from a problem with the updates.

### 8. Sharing training across devices

Decide what to split when the limiting factor is examples, model state, layer size or context length.

## Adaptation and evaluation

### 9. Teaching a base model a task

Choose between supplying facts in a prompt, continuing pretraining and fine-tuning on demonstrations.

### 10. Learning from preferences and from a teacher

Distinguish a demonstration, a preference and a teacher's predictions as sources of training feedback.

### 11. Choosing evidence that a model learned the task

Distinguish better next-token prediction from better answers on a real task.

## From prompt to generated text

### 12. Prefill turns a prompt into reusable state

Explain what prefill computes for a specific prompt and identify where the first output token comes from.

### 13. Decode grows one sequence

Trace the next two model steps without losing track of which token is being read and which is being selected.

### 14. What makes a long context expensive?

Explain why longer prompts cost more and distinguish faster attention from changes to visibility or stored state.

### 15. Where cached prompt state lives

Decide when two requests can share prompt work and when the saved work is more expensive to move than to recompute.

### 16. Choosing a token from the scores

Predict how a decoding rule can change an answer when the prompt and weights are fixed.

### 17. When guessing ahead saves work

Trace a proposed sequence through verification and identify a workload where speculation can lose time.

## Hardware and data movement

### 18. When moving numbers takes longer than using them

Distinguish a shortage of storage, a slow transfer and a shortage of arithmetic capacity.

## Quantization, step by step

### 19. Quantization begins with a coarser set of values

Describe how rounding can reduce the space used to store a weight and why the original number cannot always be recovered.

### 20. Choosing what gets rounded and at what scale

Separate the quantization target from the group of numbers that shares a scale.

### 21. How quantizers protect important information

Explain what a calibration-based method uses and when training with rounding in the loop is worth considering.

### 22. Matching low-precision formats to the device

Read a low-precision model description and specify what must be verified before selecting it.

## Running a service

### 23. What runs when a model file is opened?

Follow a checkpoint through a runtime and describe two ways the runtime can reduce overhead.

### 24. Sharing a worker among short and long requests

Predict how a scheduling decision changes the wait for a new request and the pace of an answer already streaming.

### 25. Placing a model and its requests across workers

Choose between adding a replica, splitting a model and separating the two phases of a request.

### 26. Measuring the wait a reader experiences

Read a request timeline and a workload heat map to choose which part of a serving system to measure or change.

### 27. Keeping a service responsive through change

Plan a traffic increase or model rollout while accounting for startup, failure and the cost of useful responses.

## Beyond text

### 28. When the input is an image, a video or a search query

Distinguish an input representation used for generation from an embedding used for retrieval.

### 29. From speech to text and from text to sound or pictures

Compare text generation with two different ways of producing continuous media.

## Putting it together

### 30. A decision from prompt to passenger

Use a service trace and task results to choose one intervention, one comparison and a condition for reversing it.
