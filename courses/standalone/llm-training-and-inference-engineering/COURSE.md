# LLM Training and Inference Engineering

You type “Gate opens at” and a model continues with “noon.” Where did that word come from? Follow those words through a training example, a prompt and a request sharing a busy server. At each stage, ask what the system reads, what it changes and what it can reuse.

Start with the first lesson if you have used a prompt but have never trained or served a model. You can read everything here without writing code. Each question is a chance to try an explanation in your own words before revealing a worked answer. The station examples and timings are invented for reasoning.

If you already work with models, try three questions first. Can you explain why computing a gradient does not by itself change a weight? At the instant the first answer token is selected, which positions are already in the cache? Why might a four-bit model take longer to answer than an eight-bit one? Lesson 12 compares training and serving on the same prompt. Lesson 26 shows how to read input and output lengths together. Use the subject headings in Contents to revisit any uncertain step. The final station scenario brings these decisions together.

## 1. What changes when a model learns?

### Objective

Tell a change to the model apart from a change to the text it is reading.

### How it works

Imagine a station display that reads “The next train leaves from”. A large language model (LLM) can suggest a continuation. This is an example of generative artificial intelligence (AI). The system learned patterns from examples, a process called machine learning (ML), and uses them to generate new output. Its job at this instant is small. Given the pieces of text so far, it assigns scores to the pieces that could come next. Repeating that operation can produce an entire answer. A likely continuation can still give the wrong platform.

The model contains adjustable numbers called **weights**, also called parameters. During training, examples supply many chances to predict a missing next piece. Feedback from those predictions changes the weights. A saved set of weights is part of a **checkpoint**. A single example usually makes a small contribution to a later prediction alongside many other examples.

During **inference**, a program uses the saved model to process an input, called a prompt. Suppose the prompt says “Today the next train leaves from platform four.” The model can use “four” when answering a follow-up if that message is included in its input. The next passenger can receive a different answer from the same weights because their input is different. A timetable application that needs today's actual platform should supply up-to-date information.

![Two ways a station name can affect an answer](reference/diagrams/lesson-01.svg)

A **foundation model** is trained broadly enough to adapt to many tasks. A generative pretrained transformer (GPT) is one example. You can call some models through an application programming interface (API), an agreed way for one program to request work from another. With a closed model the provider keeps the weights private. With an open-weight model you can obtain the weights subject to its license, choose where to run them and take responsibility for the service. An open-weight model can also be offered through an API.

Picture two station applications. A passenger asks about the next train and waits for the reply. This is **online inference**. Overnight, a program summarizes thousands of yesterday’s notices for staff to read tomorrow. This is **offline inference**. Both use a model. Only the first needs a response while the passenger stands there. An AI-native application builds this model capability into its main job. Decide whose task must succeed, how long they can wait, and who operates the service before choosing a larger model or a faster device.

### Practice

A passenger corrects the platform in a chat. How could the next reply reflect the correction even if the model file is identical?

**Answer.** The application can include the correction in the conversation it sends back to the model. A fresh request without that context would need another source for the correction.

### Mental model

Training changes the reusable model. Inference uses that model with the information available for this request.

## 2. How text becomes an ordered input

### Objective

Trace a short message from visible text to the first numbers a model processes.

### How it works

A **tokenizer** splits text into pieces called tokens and looks up the integer identifier, or ID, for each piece in its vocabulary. A token can cover a whole word, part of a word, a punctuation mark or bytes that represent part of a character. Spaces can belong to pieces. The exact split depends on the tokenizer. An ID is an address in a vocabulary. Its numerical size tells us nothing about the meaning of the token.

The **vocabulary** is the fixed mapping between the pieces and their IDs for this tokenizer revision. A common way to build it is byte-pair encoding (BPE). Starting with small units, the tokenizer trainer repeatedly merges a frequent adjacent pair into a new piece. The deployed tokenizer applies the learned rules. Sending a passenger’s question through it does not add words to the vocabulary. The separate embedding table gets its numerical values through model training.

For a running example, imagine a tiny tokenizer that reads “Gate opens at” as three pieces and assigns them IDs 14, 6 and 31. Spaces before “opens” and “at” belong to those pieces. The model uses each ID to look up a row in a learned table. That row, called an **embedding**, is a list of numbers the model can work with. Many positions can start from the same row. The model also needs information about order to distinguish “bus before train” from “train before bus”.

![From a prompt to three starting representations](reference/diagrams/lesson-02.svg)

A chat application has another step before this lookup. A **chat template** formats messages with the model's expected role boundaries, for example the start of a user turn and the start of an assistant reply. These markers take up space in the **context window**, the number of token positions the model and runtime can use together. The prompt and the answer usually share this budget. Switching tokenizers or adding a marker twice can change the actual sequence even when the user sees the same words.

### Practice

Two short messages contain the same number of words. Must they leave equal room for an answer?

**Answer.** Count the token IDs after formatting each message. Different words, punctuation and turn markers can yield different counts.

### Mental model

The tokenizer chooses IDs. The embedding lookup gives each position a learned starting description. Formatting and order are part of the input.

## 3. How a word acquires context

### Objective

Explain how two occurrences of the same token can acquire different meanings inside a decoder.

### How it works

Read “A boat reached the bank” and “A teller reached the bank.” If “bank” uses the same token ID in both, its starting embedding is the same. A **transformer** updates these starting descriptions through a stack of layers. In a causal language model (CLM), a decoder builds predictions for what comes next. Each position may draw on itself and earlier positions. A **causal mask** enforces that limit so a position cannot read the answer waiting to its right.

The mixing step is called **attention**. A head is one attention calculation with its own learned way of reading the input. Within one head, three learned projections read each position’s current description. A projection mixes its numbers with a learned set of weights to produce another list of numbers. Different weights produce the query, key and value (Q, K and V). Think of the query as the kind of information this position could use, the keys as features it can match against, and the values as the information it can draw in. These are learned numerical descriptions. The head gives different weights to the allowed values according to how their keys match the query. Several heads can pick up different relationships. In our two sentences, the earlier words supply different evidence for “bank.”

![One layer updates the description of bank](reference/diagrams/lesson-03.svg)

A **feed-forward network** then transforms each position's description separately. A nonlinear activation function lets it respond differently to different combinations of features. A **residual connection** adds a layer's contribution to the description already traveling through the stack. **Normalization** controls the scale of the numbers within a layer. Layer order varies across model designs. Position information also enters the computation. For example, rotary position embeddings (RoPE) rotate components of queries and keys according to position so attention can use relative offsets.

In a dense model each token uses the same feed-forward weights in a given layer. In a **mixture of experts** (MoE) layer, a learned router sends that token through a selected subset of feed-forward networks and combines their contributions. An expert is a set of weights. It need not have a human-readable specialty. Fewer active weights per token can reduce computation while the whole collection still needs storage.

To see why layers need both kinds of operation, picture one row of numbers per token and one column of weights per feature the layer will produce. Multiplying these tables mixes the input numbers into scores. A **linear layer** does this mixing and may add a fixed offset called a bias. Stacking only linear transformations with offsets would still give one such transformation. A simple activation called a rectified linear unit (ReLU) passes positive scores through and turns negative ones into zero. Now a feature can switch on for one input and stay off for another. Another activation, the sigmoid linear unit (SiLU), uses a smooth gate. It can pass a small negative signal where ReLU would output zero. A Swish-gated linear unit (SwiGLU) learns two projections. Features from one pass through a SiLU gate and control how much of the other projection gets through. Think of one path carrying a candidate feature and the other adjusting its volume.

Activation and normalization serve different jobs. Root mean square normalization (RMSNorm) measures the typical magnitude of the numbers describing one token, rescales them together, then can apply learned gains to individual features. Unlike a normalization that first centers the values, RMSNorm does not need to subtract their mean.

### Practice

At the position for “boat,” could causal attention read “bank” later in the sentence? Could “bank” read “boat”?

**Answer.** Only the second direction is allowed. This lets the model use “boat” to shape the description of “bank” while preserving the next-token prediction task.

### Mental model

Attention mixes evidence across visible positions. Feed-forward work transforms each position. Stacking those operations makes a token's description depend on its surroundings.

## 4. How documents become training examples

### Objective

Prepare a small collection for next-token learning and identify a misleading evaluation split.

### How it works

A training collection, or **corpus**, determines what patterns a model gets to practice. Suppose it contains station notices, customer questions and a hundred copies of yesterday's notice. Keeping all the copies gives that wording many more opportunities to influence updates. Curation includes checking permission to use the material, filtering broken or unsuitable records, removing unwanted duplicates and choosing a useful mix of sources, languages and examples.

Reserve some material before training. The **training split** drives weight updates. A **validation split** guides choices during development. A **test split** is held back for a later assessment. If fragments of the same notice appear on both sides of a split, a good score can reflect familiarity with its wording. Group related or near-duplicate documents before assigning splits. A time-based split can be helpful when the real task is answering about later events.

![Preparing a fair test of station notices](reference/diagrams/lesson-04.svg)

For next-token training, the input and targets come from the same sequence. Given “Gate opens at noon”, the position after reading “Gate” is scored against “opens”, the next position against “at”, and the next against “noon”, using our toy split. The complete sequence is available during training, so many positions can be scored in one pass with causal masking. This use of the known preceding tokens is called **teacher forcing**.

A batch is a group of examples processed together. **Padding** adds filler positions to make lengths line up. The setup should exclude filler from the learning target and prevent it from supplying unintended context. **Packing** puts shorter examples into a longer sequence to use space efficiently. If the examples must remain independent, their attention boundaries and targets must reflect that. An end marker alone does not prevent one example from attending to the previous one.

### Practice

A team randomly splits individual lines from many copies of one timetable. It reports excellent results on the held-out lines. What would be a stronger test?

**Answer.** Keep copies and related revisions together, then test on complete unseen timetables or later dates that fit the intended use.

### Mental model

Data preparation chooses both what counts as an example and what evidence the model will be allowed to use when it is judged.

## 5. A prediction becomes a weight update

### Objective

Follow one training step and distinguish its feedback signal from the actual change to the weights.

### How it works

Take the training sequence “Gate opens at noon.” A **forward pass** runs the current weights on the visible context. At the position for “at,” the model produces a score for each possible next token. Suppose it puts most of its probability on “night” and very little on the observed token “noon.” The **loss** measures how poorly the prediction fits the target. A common loss called **cross-entropy** assigns a penalty based on the probability the model gave the observed token. Giving “noon” little probability carries a larger penalty than giving it high probability. Training combines the penalties across the scored positions.

A **backward pass**, also called backpropagation, works back through the operations to calculate how small changes to the trainable weights would locally affect the loss. These signals are **gradients**. At this point the weights can still be exactly as they were. An **optimizer** uses the gradients to change the weights. The **learning rate** controls the size of its steps. Optimizers such as Adam also keep a running history of gradient information to guide the next step.

![The moment when learning changes the model](reference/diagrams/lesson-05.svg)

A batch of related notices may favor one pattern strongly. The next batch may supply different evidence. **Gradient accumulation** lets several small batches contribute to one update. For example, process four small batches in turn, save their gradient contributions with the appropriate scaling, then update once and clear the accumulated gradients. This can lower peak memory compared with processing all examples at once. Unequal numbers of scored tokens require care if each token should count equally.

Repeat this process over many batches for **pretraining**, the stage that builds a base model from a broad data mixture. Check validation loss along the way. Falling training loss alongside worsening validation loss can indicate **overfitting**, where fitting the examples more closely comes at the expense of performance on unseen examples.

### Practice

After four backward passes a learner finds that the weights have not moved. Which step should they look for?

**Answer.** Look for the optimizer update after the intended accumulation interval. Backward passes supply gradients. The optimizer applies them.

### Mental model

A prediction produces a penalty, the penalty produces gradients, and the optimizer uses those gradients to adjust weights.

## 6. What a training run needs to remember

### Objective

Choose a memory-saving method and explain what must be saved to resume a run.

### How it works

A training run keeps more than the weights. It may keep gradients, the optimizer's running history and **activations**, the temporary values produced as examples pass through the layers. Backward computation needs some of those values. A longer sequence or a larger batch can exhaust device memory even when the model itself fits comfortably.

Imagine keeping every intermediate draft of a notice while editing it. Keeping fewer drafts saves space if you can reconstruct a missing draft when needed. **Activation checkpointing** works in this way. It retains selected intermediate values and repeats some forward work during the backward pass to recover the rest. Smaller batches or shorter sequences can also reduce memory pressure, but shortening sequences changes the contexts the model sees.

![Two uses of the word checkpoint](reference/diagrams/lesson-06.svg)

**Mixed precision** uses different number formats for different operations. FP32 means 32-bit floating point. Two common 16-bit formats are FP16 and bfloat16 (BF16). BF16 covers roughly the range of FP32 with fewer fine distinctions. FP16 has a narrower range. Implementations may keep sensitive accumulations or optimizer state at higher precision. Loss scaling magnifies the loss before the backward pass so small FP16 gradients survive rounding. The training system removes that scale before applying the update. A faster format still needs hardware support and a check that learning remains stable.

A durable **training checkpoint** has another purpose. To resume the run, save the weights plus optimizer state, progress, the learning-rate schedule and relevant random and data-loader state. If only weights are restored, the model can make predictions, yet the next training update may differ. A restart test should check where the input stream resumes as well as whether the checkpoint opens.

### Practice

A running job fails during the backward pass. Would enabling activation checkpointing alone let it resume at yesterday's training step?

**Answer.** It would help device memory during a step. Recovery across a failure requires a durable training checkpoint and the state needed to continue reading examples and applying updates.

### Mental model

Some memory holds work needed in this step. A saved training checkpoint preserves the state needed for a later step.

## 7. Reading the progress of a training run

### Objective

Use observations from a run to tell a slow input pipeline apart from a problem with the updates.

### How it works

A **data loader** reads examples, assembles batches and delivers them to the device. A fast processor can sit idle if the next batch is still being prepared. **Prefetching** prepares a future batch while the current one is being used. It can hide part of the input wait, at the cost of holding more data in memory. Grouping similar lengths can reduce the amount of padding the device processes.

Imagine that a timetable model slows down when the collection changes from short notices to long documents. First compare actual tokens, filler positions and time spent waiting for a batch. A useful training rate counts the intended training tokens processed over elapsed time. Reporting only examples per second makes a page-long notice count the same as a one-line notice. Reporting all padded positions as useful tokens can make wasted work look like progress.

![Two observations that call for different changes](reference/diagrams/lesson-07.svg)

Performance and learning stability answer different questions. The **learning-rate schedule** sets the step size as training progresses. A warmup schedule starts with small steps and increases them gradually. A later decay reduces step size as training proceeds. **Gradient clipping** limits an unusually large gradient before the optimizer uses it. Clipping may keep one batch from causing an extreme update, but frequent clipping or a sudden loss spike deserves investigation. Inspect the actual examples, masks and numerical values before changing several settings at once.

An **epoch** is one pass through a finite training collection. A streaming run may instead use a budget of tokens or updates. Record which data revision, tokenizer and settings produced each checkpoint. To compare two plans, specify whether they saw the same useful tokens, ran for the same time or reached the same validation quality. Those are three different comparisons.

### Practice

A change doubles examples per second, but each example now contains fewer useful tokens and validation loss is worse. What else must be recorded before calling it an improvement?

**Answer.** Compare time, non-filler tokens processed, which positions were scored and held-out quality under the same evaluation conditions. A higher example count alone cannot tell you whether the run learned more in the available time.

### Mental model

Observe the input pipeline, the update and held-out quality separately. A busy device or a fast example counter cannot certify that learning is going well.

## 8. Sharing training across devices

### Objective

Decide what to split when the limiting factor is examples, model state, layer size or context length.

### How it works

A graphics processing unit (GPU) can perform many operations at once. Adding another GPU helps only if each device has useful work and receives the information it needs in time. Start by asking what is too large or too slow on one device.

With **data parallelism**, each device has a copy of the model and trains on different examples. Before an ordinary synchronized update, the devices combine gradient contributions so the replicas take a consistent step. An **all-reduce** is a collective operation that combines values from all participants and returns the result to each. Data parallelism spreads examples across devices while a full replica still has to fit on each device. **Fully sharded data parallelism** divides model state across workers, gathering the weights needed for a layer and retaining only local shares again when the full weights can be released. Sharding saves memory at the price of transfers.

![Two reasons to use several GPUs](reference/diagrams/lesson-08.svg)

**Tensor parallelism** splits work inside a layer. Devices compute pieces of the same operation and exchange partial results. **Pipeline parallelism** puts successive groups of layers on successive devices. The first group can start another small batch after passing its current result downstream. At the beginning and end, some stages wait for work. These idle intervals are called pipeline bubbles.

Long sequences and routed experts offer two more splits. **Context parallelism** splits sequence positions across devices that exchange the information needed for attention. One implementation passes blocks of keys and values around a ring so each device can consider distant positions. **Expert parallelism** places different experts on different devices. Tokens travel to the devices hosting their selected experts and the results travel back. This many-to-many exchange can stall if one expert gets most of the tokens. Strategies can be combined. A slow link or an unbalanced stage can consume the gain from another device.

### Practice

Two GPUs each hold a complete replica and each runs out of memory on the first large layer. Would distributing more examples between them solve that particular problem?

**Answer.** First check what occupies memory when the layer runs. Sharding can free space taken by other resident state, but a standard fully sharded setup still gathers the active module’s weights. If that layer alone exceeds device memory, split the layer itself, for example with tensor parallelism, and check the transfer cost.

### Mental model

Name the thing you want to split first. Examples, model state, layer operations, layer groups, positions and experts each imply a different exchange.

## 9. Teaching a base model a task

### Objective

Choose between supplying facts in a prompt, continuing pretraining and fine-tuning on demonstrations.

### How it works

A base model learns patterns in the pretraining mixture. It may complete a notice fluently yet fail to follow “Return the departure platform in one sentence.” **Supervised fine-tuning** (SFT) gives it examples of the behavior you want. Each example might pair a request and a notice with a response written in the desired style. Training again uses next-token feedback, this time on a task-specific mixture. In a response-only setup the prompt remains visible while only the answer tokens contribute to the loss.

Compare two needs. If today's platform changes at noon, put the current timetable in the prompt, perhaps by retrieving the relevant record at request time. If the model repeatedly answers with extra paragraphs, demonstrations can teach the preferred response format. **Continued pretraining** serves a different need. It exposes an existing model to more next-token examples from a domain such as maintenance reports, even when no instruction and answer pairs exist. Evaluate older capabilities as well, because further training can degrade them.

![Two kinds of adaptation data](reference/diagrams/lesson-09.svg)

Full fine-tuning updates many or all weights. **Low-rank adaptation** (LoRA) freezes the base weights and trains small additional sets of numbers called adapters. They describe a restricted set of changes that can be added to the output of selected layers. Think of the base as a common station announcement and the adapter as a learned adjustment to how its layers respond. It is more flexible than a fixed sentence appended to every prompt. A serving system can share the base among adapters, but still needs the correct base revision and the right adapter for each request.

There is a cheaper first experiment for a formatting problem. Include two examples of question and answer in the request, then ask the third question. This is **few-shot prompting**, a form of in-context learning. The examples occupy prompt positions on each request. If a fresh request omits them, the model no longer has those demonstrations in view. Fine-tuning pays for updates ahead of time so the behavior can carry over to new prompts.

### Practice

A station changes its platform assignment every few minutes. The model already follows the required format. Which part of the system needs the new information?

**Answer.** Retrieve the current assignment and include it in the request. Updating the model repeatedly would tie a changing fact to a slow training and deployment cycle.

### Mental model

Put changing evidence in the context. Use training examples when the change you want concerns the model's learned behavior.

## 10. Learning from preferences and from a teacher

### Objective

Distinguish a demonstration, a preference and a teacher's predictions as sources of training feedback.

### How it works

Sometimes it is easier to choose between answers than to write an ideal answer. Given the same timetable and question, a reviewer prefers “Platform four, according to today's notice” to a fluent guess. The pair says which answer the reviewer preferred for this prompt. A collection of such pairs can teach preferences, including accidental ones such as always favoring the longer answer.

In one form of **reinforcement learning from human feedback** (RLHF), a reward model learns to score answers from human comparisons. The language model produces candidate replies, gets scores, and is updated to favor replies with higher expected reward. **Proximal policy optimization** (PPO) is one way to control those policy updates. A policy here is simply the model's rule for choosing tokens. A model can learn to please the scorer without solving the task, so also test correctness on independent examples.

![Two signals for changing a response policy](reference/diagrams/lesson-10.svg)

**Direct preference optimization** (DPO) uses chosen and rejected answers directly in the training objective. In the standard method, a fixed reference model supplies a baseline for how likely those answers were. This allows training from recorded pairs without running the separate reward-model scoring loop described above. The quality and coverage of the pairs still matter.

In **distillation**, a student model learns to imitate a teacher. It can learn from generated answers or from the teacher's relative probabilities for possible outputs. Several plausible next tokens can provide more information than a single winning answer. A smaller student may cost less to serve, but a teacher's errors can transfer as well. If the student reproduces fluent station names but confuses platform numbers, a fluency check alone would miss the failure.

### Practice

A training file contains two replies per prompt and a reviewer's choice. Another contains a teacher's next-token probabilities. What can the second teach that the first does not record?

**Answer.** It describes how the teacher distributes probability among alternatives at a position. The first file supplies a preference between two complete replies.

### Mental model

A demonstration shows what to say, a preference ranks replies, and distillation gives a student behavior to imitate.

## 11. Choosing evidence that a model learned the task

### Objective

Distinguish better next-token prediction from better answers on a real task.

### How it works

A training loss tells you how the model scored the tokens in the examples used for an update. To see whether that carries over, evaluate a fixed checkpoint on held-out data with weight updates disabled. **Perplexity** expresses how uncertain a language model was about the observed next tokens. Lower perplexity on the same text with the same tokenization and scoring procedure means it assigned better probabilities to those observed tokens overall. A different tokenizer changes what is being scored.

For a station assistant, prediction quality is only one question. A fluent but wrong platform is a failed answer. Make a small evaluation set with known answers, score the platform and time separately, and include ambiguous notices for which asking for clarification is appropriate. Separate common cases from rare station codes and recent schedule changes. This gives the average a meaning and exposes errors it could otherwise hide.

![A test that can reveal an important mistake](reference/diagrams/lesson-11.svg)

Suppose two candidate models read the same 20 invented notices. Both answer 18 correctly. One misses two familiar station names. The other misses both notices that say a platform is closed. Equal totals hide different consequences. Examine those examples and decide which errors matter for the service. These numbers illustrate how to read a result. To choose a real model, use representative data, fixed generation settings and enough examples to cover important variations. Repeatedly choosing models on the final test set turns it into development data.

A **baseline** is the result you can already achieve, perhaps with a smaller general model or a timetable lookup. Compare a specialized model, an adapted model and a hosted model on the same passenger questions. A business customer may require every platform code to be machine-readable. A consumer may care most about hearing the answer before the train arrives. That changes the test even when both see the same model.

An intelligence benchmark samples tasks. A benchmark such as Massive Multitask Language Understanding (MMLU) poses multiple-choice questions across subjects. Other tests ask for answers to multistep arithmetic problems. HumanEval checks small code completions against tests, and SWE-bench asks for changes that resolve issues in existing repositories. An embedding benchmark such as the Massive Text Embedding Benchmark (MTEB) tests retrieval and other representation tasks. Pairwise preferences can produce an Elo-style relative rating from wins and losses. None of these scores measures your queue time. If teams tune repeatedly to a public score, their score may rise while the underlying capability stands still. This is an example of Goodhart’s law. Keep fresh task cases and a separate performance test.

### Practice

Two teams report perplexity using different tokenizers on different languages. What evidence would make a selection more defensible for your station?

**Answer.** Use the same held-out station task and comparable input conditions for both models. Check actual answer quality and failure categories. The two reported perplexities alone do not establish a winner.

### Mental model

Evaluate what the model was trained to predict and what its users need it to get right. Those questions can have different answers.

## 12. Prefill turns a prompt into reusable state

### Objective

Explain what prefill computes for a specific prompt and identify where the first output token comes from.

### How it works

Follow “Gate opens at” again. Our toy tokenizer produces IDs 14, 6 and 31. At this point the server has three integers. It has not yet worked out which times might follow “at.” **Prefill** is the first model computation over the supplied prompt. It does more than place the three IDs in rows of a table.

First, the embedding lookup gives each position its starting numbers. In the first transformer layer, the model derives a key and a value for each position as well as a query. At “at,” attention can use keys and values from “Gate,” “opens” and “at.” At “Gate,” it can use only “Gate.” Since all input positions are already known, the device can work on many of them together within a layer. The causal mask still prevents looking ahead. The next layer receives the updated descriptions and computes its own keys and values. This repeats through the stack.

![One prompt, two useful results from prefill](reference/diagrams/lesson-12.svg)

The model can retain the keys and values in a **key-value cache** (KV cache). Picture a separate set of numerical records for each attention layer. The record at a position describes what that layer can reuse about the position later. The token IDs identify pieces of text, while these records contain computed features. Higher layers can include information gathered from earlier positions. The cache does not contain the future answer.

The final description at “at” goes through an output layer that assigns scores, called **logits**, to possible next tokens. Suppose “noon” is selected. The first output token can now be returned. In this simple trace, the cache covers “Gate opens at.” The newly selected “noon” will be processed as input on the next model step if generation continues.

#### The same attention at three different moments

Keep one example in view. At the position for “at,” the causal rule is identical in all three cases. The difference is which tokens are already known and what the program does with the prediction.

- **Training.** The example is “Gate opens at noon.” The data supplies “opens,” “at” and “noon” as targets. Many positions can run through a layer together. The position for “at” must predict “noon” without seeing it. Loss, a backward pass and an optimizer step use those predictions to change trainable weights. Training can retain intermediate results for the backward pass or recompute them. An ordinary teacher-forced batch needs no persistent generation cache.
- **Prefill.** Consider the three-token prompt that ends with “at” again. All three input positions are known. They can run together under the same mask, still moving through the layers in order. Each attention layer saves keys and values for those three positions. The last position scores the first reply token. There is no target answer, backward pass or weight update in this request.
- **Decode.** The selected token is “noon” in this example. Only now is the next input known. Its query reads the saved keys and uses the corresponding values, including its own newly computed entry. Earlier queries have already done their job. Saving them would not help this new query. The step scores the following token, and the request can grow while the weights stay fixed.

### Practice

Freeze the trace just after “noon” was selected. Has the model already put a cache record for “noon” in every layer? What would you find there for “at”?

**Answer.** The ordinary one-token path has only selected “noon.” Its cache entries are computed when it is processed next. For “at,” each attention layer has already produced its own key and value during prefill.

### Mental model

Prefill reads all the known input, computes the state later tokens can reuse, and produces the scores used to choose the first reply token.

## 13. Decode grows one sequence

### Objective

Trace the next two model steps without losing track of which token is being read and which is being selected.

### How it works

After prefill, imagine the server has emitted “noon.” **Decode** continues a single sequence by taking the token just selected and running it through the model at the next position. At each layer, “noon” supplies a new query, key and value. Its query can consult the saved keys and values for “Gate opens at” and its own key and value. The cache grows to include “noon.” The output scores at this new position can now select a following token, perhaps a period.

Repeat the distinction aloud. The step that *reads* “noon” can *select* the period. A later step that reads the period might select an end-of-sequence token. Generation can stop when the model selects an end marker, a configured stop condition is met, or an output limit is reached. In a basic autoregressive model, each next position depends on which token was actually selected at the preceding one.

![What goes in and what comes out at each step](reference/diagrams/lesson-13.svg)

Without a cache the model could process the full growing text again at each step. For causal attention the earlier positions cannot see the newly appended token, so their previously computed keys and values remain valid when the model and position settings stay the same. Reusing them saves repeated work. The new position still has to read relevant cached values and pass through all the layers.

When a service **streams**, it returns pieces of the answer as they become available. A network message may contain part of the displayed text or several tokens, depending on buffering and text decoding. Streaming can make an answer feel more responsive without reducing the work needed to finish it.

To display the result, the server **detokenizes** the selected IDs using the matching tokenizer. One ID might contribute a space and part of a word. Some byte sequences need another piece before a complete character can be displayed. A stream event can therefore contain several tokens. Across the whole trip, the passenger supplied text, the model received IDs and looked up embeddings, prefill supplied the first selection, and decode supplied later selections. The passenger sees the text assembled from those selections.

### Practice

If the user asks for a much longer answer to the identical prompt, which part of the ordinary request must repeat more often?

**Answer.** Decode must run for more generated positions. With the same prompt and no change in cache conditions, that alone does not lengthen the original prompt computation.

### Mental model

Each decode step reads the token chosen last time, extends the stored context and scores what could follow.

## 14. What makes a long context expensive?

### Objective

Explain why longer prompts cost more and distinguish faster attention from changes to visibility or stored state.

### How it works

Consider a request with a page of text and one with a whole timetable archive. With full causal attention, later positions can draw on all earlier positions. During prefill, adding pages creates more positions to process and more pairs of positions that can interact. During decode, one new position has more past keys and values to consult. The KV cache stores keys and values for retained positions across attention layers. Several active long requests therefore compete for device memory even when they share the same model weights.

There are different ways to address the cost. **FlashAttention** changes how attention is computed. It works on tiles small enough to reuse in fast on-chip memory and combines partial results. This avoids writing a large intermediate table of attention scores out to slower device memory. For the same full-attention problem it still considers the allowed positions. It does not make the distant timetable entries invisible.

![Two different changes to attention](reference/diagrams/lesson-14.svg)

**Sliding-window attention** changes the pattern of access. Each position directly sees only a bounded recent span within such a layer. Stacking layers can carry information farther, and some architectures mix local and global layers. Whether an old fact can still affect a later answer depends on that design. Dropping the oldest cache entries arbitrarily in a model trained for full attention can change its answers.

Another design shares stored features. In **multi-head attention** each query head conventionally has its own key and value head. **Grouped-query attention** (GQA) lets several query heads share a key and value head. **Multi-query attention** (MQA) shares one key and value head among all query heads in the layer. Fewer distinct keys and values per position reduce cache size. The model architecture determines which sharing pattern is appropriate.

#### Four ways to handle distant information

A station name at the start of a long notice may matter at the end. RoPE gives queries and keys information about distance. Another position scheme, Attention with Linear Biases (ALiBi), adjusts attention scores according to distance. A different position rule can help a model handle longer inputs, but extending a runtime limit alone does not establish accuracy at that distance.

A model can also change *which* positions interact. Longformer lets ordinary positions read a local window while selected global positions connect across the document. Reformer uses similarity-based buckets to reduce the search for relevant positions. Its reversible layers address a separate training cost by reconstructing intermediate activations during the backward pass. These are architecture choices that require a compatible model.

A third option changes *what is saved*. In multi-head latent attention (MLA), the model learns to store a shorter list of numbers per past token. The attention calculation uses it to obtain the key and value contributions it needs. Sharing KV heads, compressing their representation and moving full-size records to a different memory tier have different consequences for a long request. A fourth option changes the sequence mechanism itself. A selective state-space model such as Mamba updates a compact running state according to the input. Its state summarizes past input instead of keeping an ordinary attention entry for each earlier position.

### Practice

A vendor says its attention kernel, the device program that carries out the calculation, uses less temporary memory while every allowed earlier position still contributes. Another model drops direct access to positions outside a recent span. Which mechanism matches each?

**Answer.** Tiling can reduce intermediate storage for full attention. A sliding window changes which positions are directly available in that layer.

### Mental model

Long context costs depend on which positions interact, how the work moves through memory and how much state each position leaves behind.

## 15. Where cached prompt state lives

### Objective

Decide when two requests can share prompt work and when the saved work is more expensive to move than to recompute.

### How it works

Suppose one passenger asks “Station rules. Can I take a bike?” and another asks “Station rules. Are dogs allowed?” In both prompts the model begins with the same token sequence for the rules. With a compatible model, adapter, positions and other input settings, the keys and values for that exact prefix can be the same. **Prefix caching** keeps eligible blocks after one request so a later request can reuse that computation. The different question still needs its own prefill, and each answer still needs generation. Similar wording or identical text in the middle of different contexts is insufficient.

Consider how the cache is stored. Reserving one large contiguous region per request wastes capacity if answers finish early. **PagedAttention** is an attention implementation that reads keys and values from pages. A **paged cache** divides cache storage into fixed-size blocks. A small table maps consecutive pieces of a request's logical history to physical blocks that can be scattered in device memory. A request can grow by acquiring another free block. In systems that reuse only complete prefix blocks, a match ending halfway through a block may leave some common tokens to recompute.

![A shared beginning with two different endings](reference/diagrams/lesson-15.svg)

A cache is finite. **Eviction** frees a block for other work. **Offload** moves eligible state to a slower tier such as host memory, from which it can later be restored. A router can favor a worker that already has the right prefix. A long queue at that worker, or a slow transfer from another tier, can outweigh the saved prefill time. Include access boundaries in the reuse policy when serving different customers, and measure warm and cold requests separately.

On a busy worker, the freshest blocks may stay in GPU memory. Reusable blocks can spill to CPU memory, then to solid-state storage if the engine supports it. Each tier buys space at the price of a restore. Suppose an exact prefix saves 40 milliseconds of prefill, but fetching it would take 60 milliseconds while the GPU is free. Recomputing it would be faster in this example. A cache-aware router weighs locality against the queue and can also favor a worker that has the requested adapter loaded.

What if a common timetable appears *after* a different passenger question? Its keys and values can depend on that question. An experimental method such as CacheBlend reuses segments and selectively recomputes some token states to account for the new neighbors. That is an approximation with its own answer-quality test. Exact prefix sharing needs no such repair.

### Practice

A new ticket number appears before the long station rules in every prompt. Why might a prefix cache save little even if the rules are always identical?

**Answer.** The first differing tokens interrupt the matching beginning. The later rules occur in a different preceding context, so their cached states cannot simply be substituted.

### Mental model

Paging locates the blocks. Prefix matching decides which computed blocks can be reused. Routing and eviction determine whether reuse is worth the wait.

## 16. Choosing a token from the scores

### Objective

Predict how a decoding rule can change an answer when the prompt and weights are fixed.

### How it works

After “Gate opens at”, imagine the model ranks “noon,” “dawn” and “six” highly. These are illustrative candidates. A **greedy** rule takes the highest-scoring token at every step. **Sampling** uses the scores to form a probability distribution and draws a token from it. The conversion from scores to probabilities is often called **softmax**. A lower positive **temperature** concentrates more of the probability on high-scoring choices. A higher temperature spreads it out. This changes how often alternatives are drawn. It does not add knowledge of the timetable.

**Top-k** sampling keeps a fixed number of the highest-scoring candidates. **Top-p**, or nucleus sampling, keeps the smallest leading set whose combined probability reaches a chosen threshold, then samples from the retained set after adjusting its probabilities. With top-p the set can be small when one token dominates and larger when several are plausible. **Beam search** keeps several promising partial sequences alive and compares their continuations over steps. That costs more work and optimizes a sequence score that may still favor a poor answer.

![Two filters on the same ranked candidates](reference/diagrams/lesson-16.svg)

**Constrained generation** removes candidates that cannot continue a permitted pattern. Suppose the application requires a record with fields for station and platform. A grammar or supported JSON schema (a description of the allowed structure of a JavaScript Object Notation record) can limit choices as each piece is generated. The result may have exactly the right structure and still give the wrong platform. Validate both the structure and the value against the timetable.

A **logit bias** raises or lowers selected token scores before choosing a token. It can encourage a station name, but gives no assurance that the name is correct. **Function calling**, also known as a **tool call**, gives the application another option. The model might produce a structured request for a timetable lookup with a station and date. The application checks the arguments, performs an allowed lookup, and returns the result as input to another model call. An **agent** can repeat this cycle to complete a task. Measure the wait for the whole chain. Three fast model calls separated by two slow lookups can still miss a passenger’s deadline.

### Practice

The service always returns a valid station record but sometimes invents a platform number. Which check is missing?

**Answer.** Compare the platform field with authoritative evidence for the given station and time. A wrong number can still fit the required format.

### Mental model

The model scores possibilities. The selection rule controls variation and permitted form. A factual check requires evidence about the world.

## 17. When guessing ahead saves work

### Objective

Trace a proposed sequence through verification and identify a workload where speculation can lose time.

### How it works

Ordinary decode needs a costly target-model step for each new position. **Speculative decoding** asks a cheaper proposer to draft a few tokens, then lets the target model check several proposed positions in one pass. This is possible because the draft supplies candidate inputs for positions that would otherwise be unknown. Only the part that passes the verification rule can advance the sequence as proposed.

Imagine using greedy selection and drafting “noon on Sunday.” The target agrees with “noon” and would choose “today” in place of “on.” Keep “noon,” use the target's correction and discard “Sunday.” Its preceding context has changed. With sampling, an exact algorithm uses an acceptance rule and a correction distribution designed to preserve the target distribution. Matching a greedy top choice is only the teaching example. Other acceptance policies can trade quality for speed.

![A mismatch ends the usable draft prefix](reference/diagrams/lesson-17.svg)

A small draft model is one option. An **n-gram** proposer can find the latest group of tokens in earlier text and suggest what followed it before. Lookahead decoding can build and check candidate continuations through parallel guesses. **Medusa** adds prediction heads that propose a tree of possible continuations. The target can check branches together while each position sees only its own ancestors. **EAGLE** uses learned intermediate model features to help draft continuations. EAGLE-2 uses confidence to grow more promising branches. EAGLE-3 combines features from several layers and trains the drafter to handle its own earlier predictions. These approaches differ in training, memory needs and verification policy. A cache for the original prompt and a proposer address different costs.

Consider copying repeated timetable boilerplate versus writing a novel explanation of a delay. A cheap proposer may predict long stretches of the boilerplate correctly. If the target rejects early on most novel sentences, draft computation, verification and extra memory can outweigh saved steps. Measure accepted tokens per verification and end-to-end timing under representative concurrency.

### Practice

A team doubles its draft length but keeps only the first draft token on most steps. Why might responses take longer?

**Answer.** It spent work proposing and checking later positions that rarely survived. Acceptance, proposer cost and the target's batch capacity all affect the result.

### Mental model

Drafting creates opportunities to verify several positions together. Only useful verified progress can repay the cost of guessing.

## 18. When moving numbers takes longer than using them

### Objective

Distinguish a shortage of storage, a slow transfer and a shortage of arithmetic capacity.

### How it works

A model's numbers have to fit somewhere, travel to the units that use them and pass through those units. These are three different constraints. **Capacity** is the amount of storage available. **Bandwidth** is how much data a path can carry in a given time. **Compute throughput** is how much arithmetic the device can carry out in that time. A device can have ample space and still spend most of a step waiting for data.

Picture one passenger at a ticket window. If the clerk fetches an entire timetable for one question, the walk to the shelf takes longer than looking up the entry. If many passengers ask while the timetable is open, the clerk can do more useful work per trip. On a GPU, high-bandwidth memory (HBM) stores large amounts of data near the processor. Much smaller on-chip storage, including static random-access memory (SRAM), can feed nearby arithmetic units quickly. Reusing numbers there reduces repeated trips to larger memory.

![Two different measurements on the same device](reference/diagrams/lesson-18.svg)

During prefill, many known positions can use the same weights, often giving the device plenty of arithmetic. During single-request decode, a dense model may read a large share of its weights for each new token, making memory bandwidth important. Longer histories add cache reads. Larger batches reuse weights across more sequences. The actual limit depends on shapes, hardware and the implementation. A device's advertised peak arithmetic rate cannot tell you which limit applies.

A central processing unit (CPU) can also run a model. A discrete accelerator has its own device memory and communicates with the host over a link such as PCI Express (PCIe). Some laptops and phones share physical memory between CPU and accelerator. Shared memory changes where copies are needed, while memory capacity, bandwidth, power and supported operations still constrain the model. On supported NVIDIA devices, Multi-Instance GPU (MIG) can partition compute and memory resources among smaller workloads. Each instance then has a smaller budget for the model and its requests.

#### Following one tile of numbers

A vector is a list of numbers. A matrix is a grid. For one new token, a layer can multiply its weight matrix by a single vector. Put many known prompt positions or independent requests into rows and the operation becomes a matrix multiply that reuses the same weights. The GPU has enough independent work to process many rows and columns in parallel. General matrix multiplication (GEMM) computes many weighted combinations at once. On an NVIDIA GPU, a **thread** handles a small part of this work. Groups of 32 threads called warps execute on a **streaming multiprocessor** (SM). General arithmetic units, often called CUDA cores, handle many individual operations. Tensor Cores handle supported matrix tiles, and special function units (SFUs) handle certain functions such as approximate reciprocals or exponentials. Matching the shape and number format to the available units matters.

Imagine fetching a tile of weights once and using it for several rows. Private registers hold immediate operands. Shared memory lets cooperating threads reuse a tile, and hardware caches keep recently read data near the compute units. L1 is local to an SM and L2 serves the wider device. Some designs also have local instruction caches called L0. Reuse can avoid another trip to device memory (often called VRAM). Capacity tells you whether the whole job fits. **Arithmetic intensity** asks how much useful arithmetic you do for each byte moved at the memory boundary you are studying.

A **roofline model** compares that amount of reuse with the device’s balance of arithmetic speed and memory bandwidth. If the math units finish a tile before the next one arrives, the operation can be memory-bandwidth-bound. Reducing traffic can help. If tiles are always ready and the units are saturated, it is compute-bound and faster arithmetic can help. Floating-point operations per second (FLOPS) is a rate for a specified precision. An advertised sparse peak may assume a particular pattern of zeros. For example, a supported two-out-of-four sparse layout leaves only two stored weights in each group of four. The kernel can skip the missing contributions. A dense model using a different precision cannot claim that peak. Small jobs can also be limited by launch delays below either ceiling.

#### What fits beside the weights?

Use decimal gigabytes throughout this example. There are eight bits in a byte, so sixteen-bit floating-point (FP16) weights use two bytes each. Eight billion such parameters occupy about 16 GB for weights alone. Eight-bit floating-point (FP8) codes occupy about 8 GB before scales and other metadata. On suitable hardware, those saved bytes may leave room for more active histories. Test timing and answer quality before accepting the conversion. On an illustrative 80 GB GPU, a different model with 60 GB of resident weights leaves 20 GB. Suppose activations, kernel workspace, temporary buffers, communication buffers and runtime reserves together occupy 6 GB during the busiest step. That leaves at most 14 GB for cache blocks under those assumptions.

![How an 80 GB worker divides its memory](reference/diagrams/memory-budget.svg)

One passenger with a long history can occupy as many blocks as several short conversations. At a hypothetical 2 GB of private blocks per active request, seven would fill the 14 GB. If each request grows to 3 GB, only four such requests fit with whole-request accounting. Shared prefixes, the model’s KV heads, block rounding and engine reservations change the numbers. A scheduler can use free blocks and expected growth to decide which request to admit. A pool can be reserved at startup even while most blocks are unused. Measure occupancy inside the pool as well as allocated GPU memory. If there is no space for the next allocation, the runtime can report an **out-of-memory** (OOM) error.

#### Reading the hardware label

An **instance** is a provisioned machine with some combination of host processors, RAM, accelerators, storage and links. A multi-GPU node has multiple physical devices. MIG partitions one supported physical GPU into smaller isolated devices. A small transcription workload might fit a partition. A single large model might instead need several whole GPUs exchanging results.

Ampere (A100), Ada Lovelace (L4 or L40S), Hopper (H100 or H200) and Blackwell (B200, with B300 in Blackwell Ultra) identify NVIDIA architecture families and products. Look up a specific device’s available memory, bandwidth, supported arithmetic and links. H200 adds memory capacity and bandwidth within the Hopper family. Blackwell adds support for lower-precision block-scaled matrix work. A Grace Hopper (GH200) or Grace Blackwell (GB200) superchip pairs a host CPU with a GPU or GPUs. Vera and Rubin likewise name the CPU and GPU roles in NVIDIA’s Vera Rubin platform. A roadmap name such as Feynman gives you no measured latency for an application.

A PCIe card and an SXM module are different physical options. SXM systems can offer different power and interconnect configurations. NVLink carries data between supported devices. NVSwitch connects multiple NVLink endpoints into a fabric. An NVL72 system connects 72 GPUs in one such domain. To split a layer, verify the links between the exact devices you will use.

Outside this family, an AMD Instinct GPU or a purpose-built chip such as Google’s tensor processing unit (TPU) or AWS Inferentia needs its own supported software. Dedicated dataflow and wafer-scale accelerators make still different choices about where arithmetic and memory sit. On a desktop, phone or browser, the tighter limits are often available memory, energy and supported operations. Keeping the model on the device can also remove a network round trip. Compare a complete request on the intended runtime.

### Practice

A model loads easily but produces one token slowly, and the device spends much of that step reading weights. Would a larger memory capacity alone fix the measured wait? Now suppose only 4 GB of the worker’s cache budget is still free. Can it admit two requests that each need another 3 GB of private blocks at the same time?

**Answer.** Extra capacity helps a model fit. A bandwidth-limited step needs fewer bytes moved, better reuse or a faster path. Check that diagnosis at the intended batch size. The two requests need 6 GB together, so the worker could admit one and queue the other. Changing admission protects capacity but does not by itself speed up a weight read.

### Mental model

Capacity answers “can it fit?” Bandwidth answers “how fast can it move?” Arithmetic capacity matters when the numbers arrive quickly enough to keep the device busy.

## 19. Quantization begins with a coarser set of values

### Objective

Describe how rounding can reduce the space used to store a weight and why the original number cannot always be recovered.

### How it works

**Quantization** represents numbers using a smaller set of allowed values. Imagine that a station map prints walking distances only in ten-meter increments. A measured distance of 43 meters might appear as 40, and 47 as 50. The map needs fewer distinct labels over a fixed range. A reader can recover the printed distance, but the label cannot tell them whether 40 originally meant 39 or 43. A model has no meters inside it. The analogy is about choosing representative values.

Consider a small group of weights. The conversion assigns each weight a code for a nearby allowed value. A **scale** connects the stored code to a value the layer can use. Imagine that each step in a simple, zero-centered code stands for one tenth. Code 4 then represents 0.4, so an original weight of 0.43 could be stored as code 4. With a different scale the same code would mean a different value. Some integer schemes also store a **zero point**, the code representing a real value of zero. **Dequantization** interprets a code using that information to obtain an approximate weight for computation. Less storage per code can reduce memory traffic as well as the size of the model file. Scales, other model components and temporary buffers still take space.

![Reading a rounded value](reference/diagrams/lesson-19.svg)

A bit is one binary digit. Four bits can encode 16 distinct patterns. A four-bit weight format must make those patterns count. If the allowed span is very wide, nearby small weights may fall on the same representative value. If the span is narrow, extreme values fall outside it and may be **clipped** to the nearest endpoint. **Symmetric** integer schemes typically use a range centered on zero. **Asymmetric** schemes can shift the range to fit values concentrated on one side. Neither choice can preserve every input.

### Practice

Two nearby weights receive the same code and use the same scale. After conversion, can the model file tell you which one was originally larger?

**Answer.** Those two pieces of stored information now describe the same value. Recovering the original ordering would require additional information. The important engineering question is whether that lost distinction affects the task.

### Mental model

Quantization spends fewer codes on the values a model uses. The scale gives the codes meaning, and rounding or clipping can erase useful distinctions.

## 20. Choosing what gets rounded and at what scale

### Objective

Separate the quantization target from the group of numbers that shares a scale.

### How it works

Three collections of numbers play different roles. **Weights** hold learned parameters and stay fixed during ordinary serving. **Activations** are intermediate values that depend on the current input. The **key-value cache** holds attention state for a growing sequence. A weight-only scheme reduces weight storage and traffic. Quantizing activations changes how intermediate work is represented. Quantizing the cache can increase the number of long histories that fit while adding conversion work and possible attention error. A smaller model download says little about the cache cost of a long conversation.

Suppose most weights in a layer lie in a narrow band, except for one much larger number, an **outlier**. One scale for the entire array of numbers, called a **tensor**, must either accommodate that outlier or clip it. Accommodating it can leave few useful levels for the ordinary weights. Give several smaller groups their own scales and the outlier can affect just its group. Per-channel scaling uses separate scales along a meaningful dimension such as output features. Groupwise scaling divides weights into smaller blocks. More scales cost space and complicate the work a kernel performs.

![One outlier under two scaling choices](reference/diagrams/lesson-20.svg)

**Calibration** runs representative inputs through the model to learn about the values encountered during use. Activation ranges from short English notices might be poor guides for long multilingual tables. Include the inputs that matter, especially infrequent costly mistakes. Static activation quantization uses parameters chosen ahead of serving. Dynamic approaches derive some parameters from values encountered at runtime, which can adapt to variation at the cost of more work. Some weight-only conversions can select scales from the weights without a calibration dataset.

### Practice

A model fits, but long conversations fill memory as new tokens arrive. Which target would you inspect before changing the weight format a second time?

**Answer.** Inspect cache occupancy and the precision of cached keys and values. Lower cache precision may help that particular pressure. Check attention-sensitive tasks and token timing after conversion.

### Mental model

The target tells you which bytes change. The scale group tells you which values must share a compromise. Calibration tells you what that compromise looks like on representative inputs.

## 21. How quantizers protect important information

### Objective

Explain what a calibration-based method uses and when training with rounding in the loop is worth considering.

### How it works

**Post-training quantization** (PTQ) converts a model after normal training. Start with the simplest baseline, rounding weights in each group to the nearest allowed values. The rounded weights can change a layer’s outputs. Whether that matters depends partly on the inputs that reach the layer. A small rounding error in a weight used by a very large activation can influence the output more than an equal error elsewhere.

Three named methods approach this problem differently. **Activation-aware Weight Quantization** (AWQ) observes activations during calibration and uses them to identify important weight channels. It rescales channels to protect their contribution when weights are rounded. **GPTQ** is a post-training weight quantizer. It quantizes portions of a layer in sequence and adjusts the weights still awaiting conversion to compensate for errors, guided by calibration inputs. **SmoothQuant** rescales corresponding activations and weights in opposite directions. Before rounding, the two changes preserve the layer's operation. The goal is to make extreme activations easier to represent when both weights and activations use low precision.

![Two chances to account for rounding](reference/diagrams/lesson-21.svg)

If conversion alone loses too much quality, **quantization-aware training** (QAT) lets the model adapt. During forward passes the training system simulates the effects of the intended rounding, often while retaining higher-precision trainable weights. The updates can compensate for the errors the model will encounter. The resulting model still needs conversion into the actual inference format. This requires training data and compute, so first check whether a simpler conversion meets the goal.

Consider stations with rare three-letter codes. A converted model does well on general text but confuses two codes frequently. Try representative calibration material and inspect those errors separately. A higher-precision sensitive layer or QAT may be appropriate if a measured improvement justifies the cost. A method name alone cannot explain the failure. Keep the original checkpoint, input and scoring rule fixed while comparing.

Another way to protect important features is to give them different arithmetic. LLM.int8() handles unusually large feature dimensions at higher precision while most of the matrix multiply uses eight-bit integers. A mixed-precision conversion can also leave a sensitive layer, such as the one producing final scores, at its original precision. Test the errors that drove the choice.

**Pruning** removes selected weights, often by setting them to zero. SparseGPT chooses weights to remove from a trained model and adjusts surviving weights to limit the error on calibration inputs. Rounding a value to a shorter code and removing its contribution are different operations. A dense kernel may still multiply by every zero. Storage and speed benefits depend on the supported sparse layout and kernel.

### Practice

A converter reports “activation-aware” and produces a weight-only model. Is that inconsistent?

**Answer.** A method can observe activations to decide how to round weights while continuing to use higher-precision activations during serving. What informs the conversion and what gets stored are separate decisions.

### Mental model

PTQ uses information available after training. QAT lets updates experience simulated rounding. Both need evaluation on the errors that matter to the intended use.

## 22. Matching low-precision formats to the device

### Objective

Read a low-precision model description and specify what must be verified before selecting it.

### How it works

A four-bit label tells you the number of bits in a code. Its interpretation depends on the format. **INT4** and **INT8** are integer formats commonly combined with a scale. In a floating-point format, the exponent bits help set the magnitude, and the fraction bits (often informally called the mantissa bits) refine a value within that range. The span from the smallest to the largest usable magnitude is its dynamic range. Within a given scale the spacing can grow for larger values. Two eight-bit floating-point (FP8) variants illustrate the trade. E4M3 devotes more bits to fine distinctions than E5M2, while E5M2 covers a wider range. Six-bit and four-bit floating-point formats make still tighter compromises. Support depends on the device and its software.

**Block scaling** lets a group share a scale. Microscaling formats such as MXFP8 and MXFP4 store a scale alongside each small group. For example, MXFP4 uses groups of 32 values with a power-of-two scale. NVIDIA's NVFP4 uses groups of 16 values with an FP8 local scale and an additional scale for the tensor. The smaller groups and finer scale choices can represent local variation better at the cost of scale metadata. The formats have different layouts and require appropriate kernels. Four-bit NormalFloat (NF4) uses a different set of representative values designed for weights that cluster around a central value, with relatively few far from it.

![From a precision label to a defensible choice](reference/diagrams/lesson-22.svg)

**Quantized low-rank adaptation** (QLoRA) combines a quantized, frozen base model with trainable low-rank adapters. During adapter training the system can read the base weights in a compact format and perform arithmetic at higher precision. It saves base-weight memory while allowing the adapter to learn. It does not mean the entire training run, including gradients and optimizer state, uses four bits.

On a laptop a compact model might be the only candidate that fits. On a server the same file might require unpacking or conversion on every step. Compare memory at load and during long requests, first-token time, output pace and task quality against a higher-precision baseline. Match the prompt mix and concurrency. The smallest download and the fastest acceptable service can be different choices.

A **ternary** weight has three possible codes, for example negative, zero and positive with a scale. BitNet b1.58 trains with ternary weights. The name describes the information in a three-way choice. Packed files still need storage for codes and scales, and the runtime needs suitable operations. Simply rounding an arbitrary model to three values does not give it the behavior of one trained that way.

### Practice

Two proposed models both store four-bit weights. One fits in memory yet decodes more slowly than a larger baseline. What evidence would explain that?

**Answer.** Identify the exact format, scales and kernel selected on that device. Look for unpacking or fallback work and measure timing at the same load. Compare accuracy too, since a quick but incorrect answer misses the goal.

### Mental model

A bit width is only one property of a format. The representation, execution kernel and workload together determine the engineering result.

## 23. What runs when a model file is opened?

### Objective

Follow a checkpoint through a runtime and describe two ways the runtime can reduce overhead.

### How it works

A model file supplies data. To turn it into a response, software also needs the model architecture, tokenizer, compatible configuration and implementations of the operations the architecture requests. **Safetensors** stores named arrays of numbers. **GGUF** is a model file format that can carry weights, model metadata and several quantized layouts. **Open Neural Network Exchange** (ONNX) represents a graph of operations and can include or reference tensors. These formats carry different information. A file extension alone cannot tell you which operations or number formats your device can execute efficiently.

It helps to draw the calculation as a directed acyclic graph (DAG). Each node does work and each arrow tells you which result a later node needs. There is no cycle inside one forward pass. A generation loop can execute a forward graph again with a different token.

A framework expresses an operation such as multiplying a batch of input descriptions by learned weights. A **kernel** is a device program that executes work for an operation or part of it. A runtime chooses implementations for the model, device, shapes and precision. NVIDIA's cuBLAS supplies linear algebra routines, and cuDNN supplies optimized neural-network operations. A serving engine such as vLLM, SGLang or TensorRT-LLM coordinates model execution with work such as scheduling token steps and managing cached state. A service around the engine accepts requests and returns their outputs.

![The path from saved numbers to execution](reference/diagrams/lesson-23.svg)

#### From a framework operation to a device program

CUDA is NVIDIA’s GPU programming platform. The CUDA **driver** talks to the hardware, while the CUDA runtime library helps applications allocate device memory and launch work. PyTorch represents the model in operations on tensors. Hugging Face Transformers supplies model architectures, tokenizers and generation utilities. Diffusers assembles components for iterative media generation. These libraries express different jobs and can use the same underlying GPU kernels.

On NVIDIA hardware, cuBLAS provides basic linear algebra subprograms, including GEMM. A kernel author can use CUTLASS templates and CuTe layouts to arrange tiles across threads and memory. FlashInfer supplies kernels for inference operations such as attention. DeepGEMM specializes in particular matrix shapes and number formats. A runtime selects a compatible implementation. For example, XQA is a specialized decode attention kernel for supported shared-KV-head configurations. It implements an attention design the model already has. A kernel that excels with many prompt rows may waste most of a tile on one decode row.

**Kernel fusion** combines compatible operations so an intermediate result can be used immediately. Imagine applying a bias and then an activation. Separate kernels may write the intermediate values to device memory and read them back. A fused operation can avoid that round trip. **Graph capture**, for example with CUDA graphs, records a supported sequence of GPU operations and lets the runtime replay it with less launch overhead. Shape changes may require new captures or a fallback path. Fusion changes how work is grouped. Replay reduces the repeated cost of submitting work.

On an edge device, the runtime must also fit the tokenizer, model, cache and temporary buffers within local memory and energy limits. If a converted model fails on one device, inspect its supported operations and formats before interpreting the failure as a problem with the learned weights.

#### From a checkpoint to a served reply

A **compiler** can turn a graph of operations into a plan specialized for a device and a range of input shapes. For example, PyTorch’s torch.compile can capture and optimize parts of a model. ONNX Runtime can hand supported parts of an ONNX graph to TensorRT and use another execution provider for the rest. TensorRT can select implementations for an optimization profile that describes minimum, typical and maximum shapes. A plan tuned for short rows deserves a new test on long ones. Check the supported GPU, software version and any explicit compatibility mode before moving a serialized plan. Rebuilding may be necessary.

Now follow one station request. **NVIDIA Triton Inference Server** receives it over the network and sends it to a configured backend. The TensorRT-LLM backend connects Triton to NVIDIA’s language-model runtime. In the current PyTorch execution path, TensorRT-LLM can load a supported checkpoint directly, schedule work against other active sequences, manage their KV blocks and launch suitable kernels. The server sends the output back to the client. Older TensorRT-LLM deployments built a serialized engine ahead of time. Check which release a deployment uses before interpreting the word *engine* as a file. vLLM and SGLang also provide language-model execution and serving interfaces. A separate Triton server is one deployment choice.

On a laptop, llama.cpp can run supported GGUF models on CPU or supported accelerators. Ollama packages a local model-running workflow. WebLLM can run supported models inside a browser through WebGPU, and Core ML can run compatible models on Apple devices. If two deployments use the same weights but differ in speed, trace the tokenizer, runtime, backend, kernel choices and transfers before changing the model.

### Practice

An engine replays a recorded GPU launch sequence for each token. Has it memorized the reply to that prompt?

**Answer.** Replay reuses an execution plan. The kernels still process the current inputs and weights and produce new values. A reply cache would store a result with a different reuse condition.

### Mental model

Weights describe what was learned. The runtime chooses how to execute it, and the engine organizes that work across requests.

## 24. Sharing a worker among short and long requests

### Objective

Predict how a scheduling decision changes the wait for a new request and the pace of an answer already streaming.

### How it works

Imagine one passenger asks for a platform number while another requests a summary of a long timetable. **Concurrency** counts requests in progress. A **batch** is the particular set of work the engine processes together in one operation or iteration. Some concurrent requests may be waiting in a queue. Loading more requests into the queue does not guarantee the device can handle a larger batch.

A simple static batch starts several requests together and leaves their slots occupied until the group finishes. A two-token answer can leave an idle slot beside a long answer. **Continuous batching**, also called **in-flight batching**, revisits membership at iteration boundaries. A finished request leaves and a waiting one can enter while others keep generating. The scheduler must budget both the number of tokens it can process in an iteration and the memory needed for each active request's growing cache.

![A slot becomes useful again](reference/diagrams/lesson-24.svg)

For a service that returns one result per input, such as an embedding encoder, **dynamic batching** can hold a new input briefly to gather others for a single forward pass. That adds a small wait to share the work. In generation, the engine has an extra decision after *every* iteration. If A finishes, B still needs ten tokens and C is waiting, C can take A’s place while B continues. Keep batch size, admitted sequences, queued requests and occupied KV blocks as separate measurements.

A very long prompt creates another problem. Processing it all at once may pause users waiting for the next token of an ongoing stream. **Chunked prefill** cuts that prompt's work into smaller portions that can be interleaved with other work. The later chunks still need state from earlier chunks and the prompt still needs to be read. Smaller chunks can protect streaming pace but may delay completion of the long prefill or reduce device efficiency.

**Admission control** limits which requests enter active execution. A request can wait, be rejected according to policy or be interrupted and resumed, potentially with recomputation, when capacity runs short. Length limits and bounded queues can protect existing sessions. To evaluate a policy, test both the person sending the long prompt and the person waiting for the next word of an earlier answer.

### Practice

Under load, already-streaming replies pause every time a large document arrives. Which scheduling change would you test first, and what cost would you watch?

**Answer.** Try processing the long prefill in chunks while reserving work for active decodes. Compare gaps in existing streams and time to first token for the long document under the same arrivals.

### Mental model

A scheduler decides who gets the next turn on the device. Batching lets several requests use the same loaded weights in one operation. Token budgets and admission rules determine how people experience the wait.

## 25. Placing a model and its requests across workers

### Objective

Choose between adding a replica, splitting a model and separating the two phases of a request.

### How it works

A **replica** is another serving copy capable of handling a request. If a complete worker can serve the model but its queue grows during rush hour, a router can send independent requests to more replicas. This can reduce queueing when there is enough capacity. It will not automatically shorten one token step for a passenger who already has a worker to themselves. Each replica needs its own resources, and a new one may start with no reusable prompt cache.

If the model does not fit on one device, the devices may instead cooperate on a single request. Recall the training splits. Tensor parallelism exchanges partial results inside layers. Pipeline parallelism passes intermediate descriptions between groups of layers. Expert parallelism routes tokens to selected experts. These transfers also occur during inference. Splitting one small request across slow links can add more waiting than it removes. A **replica** can itself be a group of cooperating GPUs.

![Two layouts for the same serving model](reference/diagrams/lesson-25.svg)

Inside a server, GPUs may communicate over PCIe or a dedicated link such as NVIDIA NVLink. Across servers, the fabric might use Ethernet or InfiniBand. The actual topology, link bandwidth, message size and synchronization points matter. A local cache read, a transfer to another GPU and a transfer across a network have different costs. Choose a split after identifying which data crosses which links and how often.

**Disaggregated serving** gives prefill and decode separate worker pools. A prefill worker processes the prompt, then the system transfers or exposes its key-value state to a decode worker. A system such as NVIDIA Dynamo can orchestrate routing and the handoff. This allows the pools to scale independently or use different hardware. For example, NVIDIA described Rubin CPX as a design for compute-intensive context processing. A deployment decision still needs measurements of prefill, decode and the transfer between them on the available hardware. In a quiet station with short prompts, doing both phases on one worker may avoid an expensive handoff. Under heavy document traffic, a prefill pool may protect decode workers from long interruptions. Check transfer time and the queue at *both* pools before deciding.

Suppose a model needs two four-GPU servers. Tensor parallelism (TP) across the four fast-linked GPUs on each server splits the same layer’s matrix work. It can reduce one step’s compute time, but needs frequent exchanges. Pipeline parallelism (PP) across the servers puts earlier layers on the first server and later layers on the second. Intermediate activations cross that boundary as the request advances. Multiple requests can fill the stages. One short request alone leaves stages idle. This combination keeps the frequent exchanges within the fast group. A different network can favor a different split. In training, backward work also travels back through the stages. A serving request only needs the forward route through the layers.

Expert parallelism (EP) offers another choice for a routed model. One batch can use several experts on different GPUs at once. Tokens headed for a popular expert can leave other workers idle, and dispatching very few tokens may cost more than their computation. Measure expert load and transfers alongside tokens completed.

NVIDIA Dynamo can connect a planner that adjusts worker capacity, a router that considers worker load and cache locality, and workers that execute model steps. A key-value block manager (KVBM) tracks where blocks live. The NVIDIA Inference Xfer Library (NIXL) can move them between workers. Follow one block from producer to consumer. Adding prefill workers helps a prefill queue, but can make a saturated transfer link or decode queue worse. Scaling the two phases independently is useful only when the handoff and the new balance justify it.

### Practice

A long delay appears between prompt processing on one server and the first decode step on another. Which new part of this layout deserves its own trace?

**Answer.** Trace the cache handoff and the decode queue separately. If the transfer or wait dominates, adding prefill capacity alone may increase pressure on the slow stage.

### Mental model

Replicas spread independent requests. Model parallelism divides work within a request. Phase separation moves the request itself from prompt processing to generation.

## 26. Measuring the wait a reader experiences

### Objective

Read a request timeline and a workload heat map to choose which part of a serving system to measure or change.

### How it works

Suppose a client sends a request at the start of a second. It sees its first output token 800 milliseconds later, its second at 850 milliseconds and its third at 900 milliseconds. In this synthetic trace each arrival contains one token. **Time to first token** (TTFT) is the client wait to that first token, here 800 milliseconds. The **inter-token latency** (ITL) is the gap between successive token arrivals, here 50 milliseconds for each observed gap. **End-to-end latency**, or time to completion, covers the entire request through the chosen completion boundary. A final completion message may arrive after the last token.

![One invented client trace](reference/diagrams/lesson-26.svg)

A long first wait can include network transit, queueing, tokenization, prefill, first-token selection and buffering. It is not a direct timer around a GPU operation. A client’s **time to first byte** (TTFB) can end at the response headers. TTFT ends at the first output token. If one network chunk holds four tokens, its arrival does not reveal the three internal gaps. Specify whether the tool averages across tokens, chunks or requests. For a one-token response there is no inter-token gap to measure.

**Throughput** reports work completed per unit of time, such as output tokens per second across the whole service. One busy server can produce many tokens per second while individual users wait in a queue. **Goodput** counts useful work that also meets stated criteria, for example correct replies within a service-level objective (SLO). Define the population and boundaries. A **percentile** describes an ordered set of observations. The median, or p50, describes the middle. At p95 about 95 percent are at or below the reported value. A slow p99 exposes waits near the high end. Small samples make extreme percentiles unstable.

A trace follows the stages of one request. A load test supplies many requests under a defined arrival pattern. Compare the same prompt and output lengths, arrival rate, streaming policy, cache warmth, hardware and model revision. Separate cold starts from warmed runs and repeat trials. An average over short prompts cannot answer how long the longest documents wait.

#### Reading the shape of a hundred requests

**Input sequence length** (ISL) counts formatted prompt tokens, including role markers. **Output sequence length** (OSL) counts the tokens actually generated under a stated counting convention. An output limit is a ceiling. A reply allowed 500 tokens may stop at 12. Keep the two observed lengths paired *per request*. A published context window tells you what might fit under supported settings. It tells you nothing about how often passengers use it.

![Input and output lengths for 100 station requests](reference/diagrams/workload-shapes.svg)

Read the heat map as counts in four bins. The columns are short or long input, the rows are short or long output, and darker cells contain more requests. For this invented shift, short inputs have about 500 tokens and long ones about 20,000. Short outputs have about 100 tokens and long ones about 4,000. Each counted request appears in exactly one cell.

- **Short input, short output — 60 requests.** A platform lookup does little model work. Queueing, network or launch overhead can dominate the first wait.
- **Long input, short output — 25 requests.** Summarizing a thick timetable in one sentence means a large prefill, a large initial cache and a brief decode. Compare prefill time and cache occupancy for these requests.
- **Short input, long output — 10 requests.** Drafting a route guide from a short instruction keeps a decode slot busy. As decode processes each new position, its keys and values enter the ordinary full-attention cache. Watch inter-token gaps and how long blocks stay occupied.
- **Long input, long output — 5 requests.** Rewriting a long timetable combines an expensive prefill with a long-lived, growing cache. A few such requests can occupy much of a worker while dozens of short ones finish.

Knowing that 30 inputs were long and 15 outputs were long would not tell you that five requests were long on *both* axes. Keep a joint length distribution and capture arrival times, including bursts and jitter (variation in spacing). Compare estimated demand with actual cache blocks, active sequences, token batch size, memory high-water mark, TTFT, inter-token gaps and aggregate output tokens per second. A 90-percent busy GPU alone cannot distinguish a full cache from a slow transfer or a saturated compute unit.

#### Choosing and testing a configuration

First compare traces from a busy shift and a quiet one. The two 50-millisecond gaps in the earlier trace correspond to a pace of 20 output tokens per second (TPS) for that reader while the stream is flowing. This *perceived TPS* excludes the initial wait. A whole-service counter can be much higher when many replies stream at once.

Suppose daytime lookups favor short queues, while overnight document jobs can fill large batches. One option is a conservative common configuration. Another is a pair of workload-specific configurations, sometimes called *seasonal engines*. One might reserve small iteration budgets for the live queue and allow larger prompt chunks overnight. Route by the job’s declared needs and observed input length. The final OSL is unknown at admission, so use measured distributions, explicit output caps and a route for unexpected lengths. Splitting traffic can strand capacity or cool a useful prefix cache.

Replay the same paired lengths and arrival times against each candidate, including a burst at shift change. A fixed-concurrency test starts replacement work as requests finish. A fixed-arrival test keeps sending at its chosen rate even if the queue grows. Record task quality, tail TTFT and ITL, acceptable completions and cost. Keep the common configuration if specialization merely moves the wait to another group.

A benchmark tells you *whether* a workload met its target. A **profiler** locates work inside the run. PyTorch Profiler can connect a model operation to CPU and device activity. Nsight Systems shows when launches, transfers and kernels overlap or leave a gap. Nsight Compute examines a particular kernel’s throughput, memory traffic and occupancy. Verify a proposed kernel improvement again with ordinary uninstrumented requests, since profiling changes timing.

### Practice

At the next shift, long-input, short-output jobs replace 20 of the short lookups. The median TTFT improves, yet p95 rises and more passengers cancel. Which measurements would help you decide whether to change prefill scheduling?

**Answer.** The long-input, short-output cell now holds 45 requests. Compare arrivals, queue time, prefill time and cache blocks within each length bin. Track token gaps for streams already running. Include cancellations in the outcome counts. Try a different prompt chunk budget against the same arrivals and keep it only if more passengers get acceptable answers within their targets.

### Mental model

Measure the wait before the first useful content, the pace of the stream and the number of acceptable completions. Each reveals a different failure.

## 27. Keeping a service responsive through change

### Objective

Plan a traffic increase or model rollout while accounting for startup, failure and the cost of useful responses.

### How it works

#### What has to start?

A **container image** packages the model-serving program and its user-space dependencies. A Dockerfile is the recipe used to build an image. Starting a container runs that prepared image. Weights can be included or fetched separately from versioned storage. Pinning the base image, libraries and checkpoint makes a second replica easier to reproduce. A container still needs compatible host hardware, drivers and access to the weights. An NVIDIA NIM inference microservice packages supported model-serving software and hardware-specific profiles. Pick a supported profile and qualify its outputs and timings with your traffic.

A cold start can include waiting for a GPU node, pulling image layers, fetching weights, warming kernels and passing readiness checks. Preloading a common image or keeping a worker warm saves different parts of that wait. A Kubernetes deployment asks for a desired number of replicas. The scheduler must place each pod, a deployable group of containers, on a node with the requested resources. A job-admission queue may decide when a batch job gets GPU quota. The engine inside a running pod makes the later decision about which passenger gets the next token step.

A worker joins the ready pool once it can serve a real request. **Autoscaling** changes capacity as demand changes. Scaling all the way to zero saves idle capacity, but the next arrival may wait for a **cold start**. A warm spare costs money during quiet periods. Queue age, arrival rate, active tokens and memory pressure can explain a rush-hour delay better than average processor utilization alone.

A short **autoscaling window** notices bursts quickly but can start and stop capacity repeatedly. A longer window smooths noise but can react too late. For a train arrival at 08:00, a known surge can justify starting a replica early. Measure how many active requests each worker handles *within* the latency target, then account for headroom while new workers start. An embedding encoder, a language model and a speech synthesizer may each need a different replica count. Paying for three extra copies of the whole pipeline will not resolve a queue in just its slowest component efficiently.

#### What does the client wait for?

The client contract matters too. **Server-sent events** (SSE) can deliver text updates over a response stream. A **WebSocket** lets both ends send messages over an open connection. **gRPC** (a remote procedure call framework) can support one-way or two-way streams. The person asking which platform to board needs an answer quickly. An overnight job that summarizes notices can prioritize total completions. A client cancellation should release work when the server can safely stop it. Retrying a partially streamed answer as though nothing was sent can duplicate text for the reader.

A software development kit (SDK) can wrap Hypertext Transfer Protocol (HTTP) requests so client code can call a method and consume a stream. Reusing an open network connection avoids setup work even if every model input is unique. For an asynchronous overnight job, the service can return a job ID immediately, enqueue the work, and let the client poll that ID or receive a **webhook**, a callback when the result is ready. A timeout sets a limit on waiting. Bounded retries with backoff spread repeat attempts over time. Give a retried job a stable identity so a lost acknowledgment does not create a second billable job. Measure networking and client-side parsing as well as the worker.

#### What happens during a rollout?

A **canary** sends a small portion of traffic to a new revision and compares it with the current one. A **blue-green deployment** keeps two environments so traffic can switch between them. Keep model, tokenizer, template, precision, adapter and runtime revisions identifiable. A readiness check can send a synthetic prompt and verify a useful answer. Restrict who can send requests, keep one customer's state isolated from others and collect timings or token counts without logging private prompts by default.

![A safe way to introduce a new revision](reference/diagrams/lesson-27.svg)

With **shadow traffic**, a copy also goes to a candidate, but passengers receive only the established service’s reply. Compare the shadow’s correctness and timing without duplicating downstream actions. Mirroring costs real capacity and needs the same data permissions as the original request. A rolling deployment gradually replaces replicas. Budget for old and new workers to overlap, keep old streams draining, and admit traffic only to ready workers. Pin and roll back the complete working revision, including its tokenizer.

#### Can another location take over?

If a region fails, a fallback needs enough capacity and a compatible deployed revision in a permitted location. Interruptible, sometimes called spot, workers can suit retryable offline jobs better than long live streams. Weigh redundant capacity, data transfer, idle time and retries when comparing cost per acceptable completed answer. A cheap worker that repeatedly loses long jobs can increase that cost.

In an **active-active** layout both regions normally serve passengers. After a failure the survivors need enough spare capacity. With **active-passive**, a standby begins serving after failover. Its readiness, capacity and start time determine the wait. A geographic router may prefer a nearby healthy region, then check which locations are permitted to process the data. Residency constraints can apply separately to processing, stored prompts, caches, backups and logs. Data sovereignty includes the jurisdiction governing that data. An empty GPU in an ineligible region does not increase usable capacity.

Across clouds, a **control plane** decides placement and routing. A **workload plane** is where a cluster actually runs the model. A broad cloud provider (a hyperscaler) and a specialist GPU cloud (sometimes called a neocloud) may offer different inventory and network layouts. On-demand capacity, reservations and interruptible workers suit different demand patterns. Buying a reservation or discount and securing a particular physical allocation can be separate arrangements. **Bin packing** means finding an eligible placement that leaves useful space for other jobs. Eight free GPUs scattered over separate slow links may be a poor substitute for eight in one connected group.

A service-level objective (SLO) sets a measurable target. A service-level agreement (SLA) is a commitment with defined terms. Observe errors, stage times, queue age, cache occupancy, saturation and task quality by revision and region. An alert tied to slow or missing passenger answers tells the operator where to start tracing. For an invented shift, suppose compute, storage, network and idle capacity cost 120 currency units. If 600 answers meet the task and timing goals, that is 0.20 units per acceptable answer. Counting all attempts, including retries and failures, would hide part of the cost.

### Practice

A new revision answers quickly but silently drops the final field in a passenger notice. What should control expansion of the canary?

**Answer.** Gate expansion on task correctness as well as service timings. A failing field check is reason to hold the rollout and return traffic to the known revision while investigating.

### Mental model

Plan for the wait while capacity starts, the evidence required to serve traffic and the path back when a revision fails.

## 28. When the input is an image, a video or a search query

### Objective

Distinguish an input representation used for generation from an embedding used for retrieval.

### How it works

A **vision-language model** (VLM) can answer a question about an image. In one common design, a vision encoder turns image patches into numerical features. A learned connector translates those features into representations the language model can use alongside its text input. Some architectures insert the features into the input sequence, while others let text positions attend to them through a separate mechanism. Image detail can increase encoder work or the number of visual positions. The displayed number of words in the prompt can therefore be a poor estimate of cost.

Imagine asking “Which platform is on the yellow sign?” The language model needs visual evidence of the sign as well as the question. Reducing resolution can save work but make the tiny printed numeral illegible. A video adds time. A model may sample selected frames and encode those, so it can miss a brief platform change between sampled frames. A multimodal model may also accept audio or generate another modality if its architecture and training support that capability.

![Two possible outputs from an encoder](reference/diagrams/lesson-28.svg)

#### What crosses from vision to language?

In cross-attention, queries come from one stream and read keys and values from another. For example, a decoder can use text positions to query visual features. BLIP-2 instead uses a small transformer with learned queries to draw useful information from a vision encoder for a language model. Visual instruction tuning trains on examples of questions or instructions about images and the desired replies. An **omni-modal** system can connect several input and output types, such as speech, images and text. Check which directions a particular model actually supports.

The desired output decides which model to use. CLIP trains image and text encoders on paired examples so compatible images and descriptions receive similar representations. It can rank candidate captions without generating a sentence. Segment Anything takes an image and a prompt such as a point or box and produces a **segmentation mask**, marking the selected pixels. Locating the yellow sign, reading its lettering and explaining what it means are three distinct tasks.

A visual prompt also changes speculative decoding. SpecVLM gives a cheaper drafter a compact view of visual features and trains it to propose tokens that the target model can verify. For a small platform numeral, measure whether the drafter still proposes useful tokens and whether the final answers remain correct. Saving draft work only helps if verification accepts enough of the draft.

#### Which passage should the model read?

**Embeddings for retrieval** solve a different problem. A trained encoder can turn a query or passage into a list of numbers that describes it for comparison. **Pooling** combines position-level features into one representation, for instance by taking an appropriate average over actual tokens. One comparison called **cosine similarity** asks whether two representations point in similar directions. The scoring rule and pooling scheme must suit the trained encoder.

For a query about bicycle access, the service can retrieve nearby passages in that representation space, include selected passages in the prompt and then generate a response grounded in them. This is **retrieval-augmented generation** (RAG). Retrieval adds current evidence without updating the language model. A similar passage may concern the wrong station or date, so test retrieval relevance separately from the answer that follows.

An encoder such as BERT can use context on both sides of a word when making passage features. Sentence-BERT uses matching encoder networks to make sentence vectors that can be compared cheaply. Some retrieval systems use different prompts or encoders for the query and document sides. A **vector database** indexes precomputed passage vectors. Embed the passenger’s question, find nearby vectors and retrieve the associated text. A stale index can return an old timetable even if the language model follows its instructions perfectly.

Here, each passage usually needs one forward pass and a pooling step. There is no token-by-token answer or growing generation KV cache. Group similar lengths to spend less time padding and batch passages that fit the token budget. A serving engine such as Hugging Face Text Embeddings Inference (TEI) can batch this work. **Matryoshka representations** are trained so a prefix of a long embedding remains useful on its own. Storing fewer dimensions saves index space and comparison work. Test whether the shorter vectors still retrieve the correct platform notices. Arbitrarily truncating a different encoder’s vectors has no such training guarantee.

### Practice

A passenger asks about a sign visible for half a second. The system samples one frame every two seconds and gives the wrong answer. What would you inspect before tuning the language model?

**Answer.** Inspect the actual frames supplied, their resolution and whether any shows the sign legibly. A text decoder cannot reliably recover evidence the input stage discarded.

### Mental model

An encoder makes input usable for a downstream job. Preserving the evidence for that job matters more than the file type or the length of the text question.

## 29. From speech to text and from text to sound or pictures

### Objective

Compare text generation with two different ways of producing continuous media.

### How it works

#### Hearing the question and speaking the answer

An **automatic speech recognition** (ASR) system turns audio into text. In an encoder-decoder design such as Whisper, the encoder reads a log-mel spectrogram and the decoder generates a transcription. This grid describes how much energy reaches each frequency band over short time intervals. The bands follow a hearing-related scale, and the log transform compresses the range of loudness values. A long recording may need to be processed in chunks. Overlap or carried context can help resolve words at a boundary, although duplicate words must be reconciled. A timestamp says when words occurred. **Speaker diarization** estimates which speaker was active when. Producing an accurate transcript with anonymous speakers does not establish their real identities.

For a passenger speaking live, **voice activity detection** (VAD) estimates where speech starts and ends. Waiting longer before declaring silence can preserve the end of a sentence but delays the reply. For an hour of recorded announcements, independent chunks can be batched across the GPU or distributed across workers, then merged in timestamp order. Split near pauses and check for clipped words or speaker changes at boundaries. Larger batches can raise file throughput while making a single live chunk wait. Evaluate recognition errors as well as elapsed time.

**Text-to-speech** (TTS) goes the other way. For example, a speech model can predict a spectrogram, a representation of sound energy across frequencies over time. A **vocoder** turns that representation into audio samples. A streaming system tries to make the first playable audio available promptly and keep later chunks arriving before playback runs out. **Real-time factor** (RTF) compares processing duration with the audio duration. Generating ten seconds of speech in five seconds is faster than real time overall, yet a five-second initial wait would still feel slow in conversation.

A voice assistant can connect ASR, a text model and TTS in a cascade. A transcription error then becomes input to the next stage. A direct **speech-to-speech** model can use audio features or discrete sound tokens to carry timing and tone that a transcript might drop. A **neural audio codec** learns to encode sound into compact codes and decode those codes into a waveform. SNAC, for example, uses codes at several time resolutions. Streaming synthesis can start playback once enough codes are decoded, but subsequent chunks must stay ahead of the listener. Evaluate time to first playable sound and gaps during playback separately.

#### Generating an image from a prompt

For images, consider **latent diffusion**. In a common text-to-image design, a text encoder represents the prompt. Generation begins with a noisy **latent**, a compact numerical representation. A denoising model and a scheduler repeatedly refine that latent while using the text as guidance. A variational autoencoder (VAE) learns to encode an image in a smaller latent space and decode it back to pixels. The generator uses the decoder to turn its final latent into the picture. The repeated steps change the representation of the image as a whole. They do not append one word or one pixel to a sentence.

![What gets refined or extended?](reference/diagrams/lesson-29.svg)

A **U-Net** denoiser follows the image through progressively coarser features and back to fine detail, with connections across matching resolutions. A diffusion transformer (DiT) treats latent patches as a sequence and applies transformer blocks to them. In an SDXL base-and-refiner pipeline, the base can establish the composition and a second model can refine the remaining detail. A text encoder such as CLIP supplies conditioning. ControlNet adds a learned conditioning path for inputs such as edges or a pose. A node-based tool such as ComfyUI can expose the encoder, noise source, denoiser, scheduler and decoder as connected steps. Changing a connection or the input condition changes what the generator is asked to draw.

Suppose the prompt says “a blue ticket on a red bench.” **Classifier-free guidance** compares a prediction conditioned on the text with a prediction without that positive condition, then steers the update toward the prompt. Two predictions cost work even if they are batched into one launch. A pipeline may disable guidance late, once composition is established, to avoid the extra prediction. Test color, text alignment and fine detail with the same starting noise. There is no cutoff that works for every model and prompt.

In text decode, one token often gives the GPU little work to do with each weight it fetches. An image denoiser can reuse its weights across many patches on every step. Its matrix operations may be compute-bound even with one image. Time the denoiser, text encoder and final image decoder separately to find which part limits the whole request.

There are several ways to reduce the repeated work. A **latent consistency model** is trained to reach a consistent clean prediction from different points along the denoising path, allowing a few large steps. In a generative adversarial network (GAN), a generator learns to make samples while a discriminator learns to tell them from real ones. Generating a new sample usually needs only the generator. Adversarial diffusion distillation combines a teacher’s guidance with a discriminator’s feedback to train a fast diffusion student. TeaCache estimates when neighboring denoising steps would make similar changes and reuses computation instead of evaluating every step fully. This is approximate. In contrast, a causal text model can reuse exact keys and values for a compatible unchanged prefix. Check detail and prompt fidelity before counting saved steps.

#### Adding time to the picture

Video diffusion also has to keep appearance and motion consistent across frames. More frames or greater resolution can increase memory pressure and the work of attention across space and time. Distillation can teach a model to produce an acceptable result in fewer denoising steps. Test visual fidelity and motion at the selected settings, since choosing fewer steps in an arbitrary model can harm the result.

Inside a video model, spatial attention can connect patches within one frame and temporal attention can connect observations across frames. A train door that changes color halfway through a clip is a failure a still-image check could miss. A cascade can generate coarse frames, then refine spatial resolution or add intermediate frames. At the same duration, a higher frame rate means more pictures to model. A larger clip can require many more pairwise interactions within each denoising step. Optimized attention tiling saves memory traffic. A low-precision attention kernel such as SageAttention changes the arithmetic as well. Profile the actual steps and compare visual quality, including motion.

When a clip’s latent positions exceed one device’s budget, context parallelism distributes them across devices. Ring attention circulates key and value blocks so positions can still draw on remote frames. Compute saved per device must pay for those exchanges. Unlike text decode, the latent for an existing frame changes after a denoising step. Treating its old keys and values as an exact cache for the next step would use stale information.

### Practice

A voice assistant reports excellent text tokens per second yet the passenger hears long silences. Which observations would tell you more? If the same application generates a video, can it reuse one frame’s attention records across denoising steps as exactly as a text decoder reuses a prompt?

**Answer.** Measure time to first playable audio, later chunk arrival times and playback interruptions. Trace transcription, text generation and speech synthesis separately to find the gap. In diffusion the frame’s latent changes at each step. Reusing old records is an approximation and needs a visual-quality check.

### Mental model

Choose the unit the user consumes. Text arrives in pieces, sound must play continuously, and diffusion refines a representation into a final visual result.

## 30. A decision from prompt to passenger

### Objective

Use a service trace and task results to choose one intervention, one comparison and a condition for reversing it.

### How it works

Two stations use the same model revision. At one, passengers type short questions. At the other, software attaches a long block of common rules before each question. After the morning rush begins, passengers at the second station wait for the first word. Once it appears, both stations stream at a similar pace. Here is how to reason from that observation without assuming the cause.

Start at the input. Compare the actual formatted tokens, including the start of each prompt and its length. At the service boundary separate queue time from prefill time. In this invented case the queue stays short, cache reuse is low, and workers repeatedly process the same long rules. Tracing the inputs reveals that a unique ticket number precedes the rules. The application can keep the shared instructions first and put the ticket number in a later, request-specific message that the model still sees. Keep the role boundaries intact. Compare the formatted token sequences to check that the prefix really is identical and the ticket information is still present. Correctly scoped prefix caching now has a chance to reuse completed blocks.

![One change and a way to disprove it](reference/diagrams/lesson-30.svg)

Compare the old and new prompt order with the same model, traffic, lengths and generation settings, under both cold and warm conditions. Check cache hits, stage times, tail waits and whether the model still interprets the ticket correctly. A lower total wait with no increase in shared-prefix reuse would weaken the proposed explanation. Faster wrong-platform answers fail the task even if reuse increases. Retain the prior configuration in case the quality check fails.

Now change the story. A smaller quantized checkpoint fits twice as many active conversations in an illustrative capacity test. Timings meet the target, but it confuses station codes that the original model handled correctly. That points to another investigation. Compare original and converted models on identical prompts and settings. Check which tensors changed precision and whether calibration included rare codes. Neither a larger prompt cache nor a different queue policy repairs a verified error in a single model's output on an isolated input.

Follow one reply from the station to the passenger. Formatted text becomes token IDs, then embedding vectors. The GPU runs causal attention over the prompt, saves keys and values and scores the first output token. Each ordinary decode step processes the last selection while other passengers can share the same batch. Detokenization turns selected IDs back into readable text, and the server streams it to the passenger. Training supplied the weights ahead of time. This trip consumes device memory and time and makes no optimizer update.

Try one further change in the station’s traffic. On a festival evening, the same number of passengers arrive, but many ask for lengthy route explanations. A joint length heat map shows a move from short-input, short-output to short-input, long-output. If TTFT stays steady while cache occupancy and streaming gaps rise, a faster prefill engine is a weak first experiment. Compare active decode sequences, peak memory and acceptable replies per unit of cost at the same arrivals. Then test one lever, such as lower-precision KV storage. Require the model to retain the correct transfer station near the start of a long itinerary. The speed comparison and the memory-sensitive quality check belong to the same decision.

### Practice

On a third route prompts are short and unique, the first token arrives promptly, later token gaps grow only under peak load, and factual accuracy is stable. What would you compare and what outcome would make you reject your idea?

**Answer.** Compare active sequence counts, scheduler iterations and cache pressure at quiet and peak times. Test one change such as a bounded active batch at the same arrivals. Keep it only if tail token gaps and acceptable completions improve without moving an unacceptable delay into the queue. A matching prefix is absent, so the second station's prefix-caching change has little basis here.

### Mental model

Use the symptom to locate a stage, propose a mechanism, and change one condition that mechanism predicts will matter. Judge the result using both task quality and the passenger's experience.
