# An Intuitive Guide to LLM Training and Inference

This guide is for researchers and engineers familiar with AI. You can read it without writing code, creating an account or using specialized hardware. The station examples, timings and traffic counts are hypothetical.

Follow `Gate opens at noon` from [tokenization](index.html#lesson-02) through a [weight update](index.html#lesson-05) to [prefill](index.html#lesson-12) and [decode](index.html#lesson-13). If you can already explain which positions are cached when the first answer token appears, start with the [memory budget](index.html#lesson-18-weight-and-kv-cache-budgets) or the [workload analysis](index.html#lesson-26-input-and-output-length-distributions).

Use the table of contents to find a lesson and the links below its objective to jump to a topic. The [final case](index.html#lesson-30) asks you to diagnose a slowdown and an incorrect answer on the same service.

## 1. Model types, training and inference

### Objective

Choose a **model type** and **inference mode** for a task, and explain when the weights change.

### Types of models

Compare model types along two dimensions. **Task scope** tells you which jobs a model can perform. **Domain** tells you which subjects it handles well. A model can specialize in one field and still perform many tasks.

- A **foundation model** learns from a large, diverse dataset during **pretraining**. You can adapt it to many tasks by changing the prompt or training it further.
- A **task-specific model** is trained for a particular job, such as detecting a platform change. It can start from a foundation model and specialize through further training called **fine-tuning**.
- A **general-purpose model** handles many tasks across a range of subject areas.
- A **domain-specific model** specializes in one field.

GPT-3 is both a large language model and a foundation model. The first label describes its scale and focus on language. The second describes how broad pretraining makes it reusable across tasks. A foundation model can also be domain-specific. One trained on diverse railway documents might summarize maintenance logs, translate notices and answer passenger questions.

A detector can flag a notice that says, “Train 18 has moved from platform 4 to platform 6.” A reusable language model could also translate the notice or answer “Where do I board?” Test the jobs separately. A correct alert tells you little about whether a translation preserves the direction of the change.

#### Quiz

An app’s only job is to flag platform changes. Can you infer that its model is task-specific? What would you check?

**Answer.** No. The app might give a foundation model the same prompt every time. Check the training objective, any subsequent fine-tuning and performance on other tasks before classifying the model.

#### Tips

For the detector, count missed changes and false alarms. To test the answering model, swap platforms 4 and 6 in the notice. The answer should change to 4.

### Fixed weights during inference

**Training** adjusts the model’s numerical parameters, or **weights**. In next-token training, a language model assigns scores to the possible next units of text, called **tokens**. Prediction errors guide updates to the weights. A **checkpoint** stores a version of those weights.

**Inference** uses the trained weights to process a new input. In ordinary generation, the weights stay fixed. The model scores possible next tokens given the input, or **prompt**. The generation software selects one token and appends it to the context for the next step.

The station app reads the current departure board and supplies “Train 18 leaves from platform 6” with the passenger’s question. The model can now answer “Platform 6” even if the board previously said 4. The app supplies the live fact. The same model can use **reasoning** to derive a conclusion. Given a 10:30 departure and a rule that boarding closes five minutes earlier, it can infer that boarding closes at 10:25.

![How training and a new prompt can change a reply](reference/diagrams/lesson-01.svg)

#### Quiz

A correction changes the next reply in a chat. Will a new session automatically know the correction?

**Answer.** No. The app may have included the correction in the chat history. A fresh session needs the fact in its own input or another way to retrieve it. Correcting the reply did not change the weights.

#### Tips

To reproduce an unexpected answer, keep the checkpoint fixed and compare the complete inputs, including retrieved facts and chat history.

### Types of inference

**Online inference** serves a live request under a response deadline. **Offline inference** processes a collection of requests for later use. A passenger waiting for a platform number needs low latency. An overnight job summarizing the day’s notices needs to finish by morning. Both jobs can use the same checkpoint.

An online service can group several live requests into one batch. What distinguishes the two modes is whether a caller is waiting for a response in real time. Either mode can use batching or run without internet access.

#### Quiz

A station kiosk runs a model locally without a network. It answers a passenger immediately. Which mode should its performance test simulate?

**Answer.** Online inference. Replay arrivals and measure how long a passenger waits, including time in the queue. An overnight batch benchmark could hide that delay.

#### Tips

Set separate deadlines for the first useful output and the completed task. A quick opening sentence can mask a late answer.

### Model access and serving capacity

Developers of **open-weight models** release the trained weights under a license. With a closed-weight model, the provider keeps the weights private. Either kind can be served through an application programming interface (API). With self-hosting, your team chooses the runtime and operates the service.

An **AI-native application** depends on the model for its core function. It might call a single general model for every notice or run a small detector first and call a translator only for changed notices. The second design can cut translation costs, but every missed detection now prevents a translation. Measure accuracy and delay across the whole chain.

Self-hosting can make sense when you need a specialized runtime or can keep dedicated workers busy. A shared, metered API can suit sporadic activity. Dedicated capacity can give you more predictable access to compute, but you may pay for idle time. A consumer app with commuter peaks and a business customer with a contracted response deadline can justify different choices.

#### Quiz

A vendor serves open weights through a paid API. Can you assume that you control batching or have dedicated GPUs?

**Answer.** No. The license governs access to the weights. The hosting agreement determines capacity, isolation and scheduling controls.

#### Tips

Compare total cost per successful task for the expected traffic mix. Include idle time, retries and operator effort.

## 2. Tokenization and the context window

### Objective

Trace **token IDs** from input to output and budget the **context window** for a reply.

### Tokens, vocabulary and encoding

A **tokenizer** maps text to integer **token IDs** using a **vocabulary**. An ordinary text token can represent a word, a punctuation mark, a word fragment or part of a character’s byte sequence. Special tokens can mark boundaries or roles.

**Byte-pair encoding (BPE)** is one way to build the vocabulary. During tokenizer training, this method starts with small units and repeatedly merges a frequent adjacent pair into a larger piece. Once built, the tokenizer uses the learned merge rules and its fixed vocabulary to encode new text, including training examples and inference prompts.

In a small example vocabulary, the tokenizer splits `Gate opens at` into the three tokens “Gate”, “ opens” and “ at”. The spaces belong to the last two pieces. In this example, the tokenizer looks up each piece and passes the resulting IDs `[14, 6, 31]` to the model. Another tokenizer can split the same text differently or assign different IDs.

#### Quiz

A new tokenizer assigns different IDs to the same text pieces. Is a matching token count enough to use those IDs with the original model?

**Answer.** No. The model uses each ID to look up a learned vector in a table. A different ID can select the wrong row even when the sequence fits.

#### Tips

Store the tokenizer revision with the weights. Test leading spaces, Unicode and special tokens when converting a model.

### Embedding lookup and detokenization

The model uses each input ID to look up a learned vector, or **embedding**, in its embedding table. Every occurrence of token 14 starts with the vector in row 14. The model uses these embeddings and their positions to score the possible next tokens. The generation software uses those scores to select one token ID. Suppose it selects `9`.

The tokenizer uses the same vocabulary in the other direction. Token ID `9` maps to “ noon”, including the leading space. Appending that piece to the prompt gives `Gate opens at noon`. For a longer reply, the tokenizer decodes the sequence of generated IDs into readable text. This conversion back to text is called **detokenization**. Sometimes it takes several tokens to display one word or character.

![One vocabulary for encoding a prompt and decoding a reply](reference/diagrams/lesson-02.svg)

#### Quiz

Compare two cases. In the first, you type `Gate opens at noon`. In the second, you type `Gate opens at` and the model continues with “ noon”. Where does token ID `9` come from in each case?

**Answer.** In the first case, you supplied “ noon”, so the tokenizer looks up token ID `9` while encoding your input. In the second, the generation software selects `9` using the model’s scores. The tokenizer then looks up `9` to display “ noon”. Both cases use the same vocabulary entry.

#### Tips

Compare the generated IDs before comparing displayed strings. A display layer can hide leading spaces or incomplete byte sequences.

### Chat templates and context limits

A **chat template** formats the conversation for the model. It can add markers that identify each speaker and indicate where the assistant’s reply begins. These markers also take up token positions in the **context window**, the space available for the prompt and generated reply together.

Adding a turn marker twice uses extra positions. Even two questions with the same number of words can leave different amounts of room for a reply.

#### Quiz

An 8,192-token window already holds 7,900 tokens after formatting. Can you promise 400 new tokens?

**Answer.** No. Only 292 positions remain under that combined limit. Shorten the input or lower the requested output budget, allowing for any additional control tokens.

#### Tips

Measure the final formatted prompt with the deployed tokenizer. Counting only user-visible words misses instructions, tool descriptions and role markers.

## 3. Transformer layers and causal attention

### Objective

Trace how **self-attention** and **feed-forward layers** give a token a context-dependent representation.

### Hidden states and causal masking

A **decoder-only transformer** processes token embeddings through a stack of decoder layers without a separate encoder. Each position has a vector called its **hidden state**. The hidden layers update these vectors. The output layer turns the final hidden state at a position into scores for the next token. The tokenizer handles the separate job of turning selected IDs back into text.

In a **causal language model** (CLM), the prediction at each position can depend on the current token and earlier tokens. A **causal mask** rules out later positions even when the whole training sentence is available. Compare the two sentences “A boat reached the bank” and “A teller reached the bank” in a causal decoder. Suppose each word occupies one token and “bank” has the same ID in both sentences. Its input embedding is identical, but its visible context differs.

#### Quiz

Can the hidden state at “boat” in this causal model already depend on the later word “bank”?

**Answer.** No. The mask excludes “bank” at that position. When the model reaches “bank”, it can use information from the earlier token “boat”.

#### Tips

Change only the later token IDs. Keep earlier IDs and positions fixed. Disable dropout, which randomly suppresses some activations during training. If the earlier scores change substantially, check the causal mask.

### Queries, keys and values in self-attention

**Self-attention** lets one position draw information from visible positions in the same sequence, including itself. In standard multi-head attention, each **head** applies three learned transformations, called projections, to a position’s hidden state. The three resulting vectors have different jobs.

- The **query (Q)** expresses what information would help update this position. At “bank”, one head might look for evidence about the setting.
- A **key (K)** represents features of a position that a query can match. The key at “boat” might match a feature the query seeks.
- A **value (V)** carries the information that position can contribute. A strong match can give the features from “boat” more influence on the representation of “bank”.

The model learns the projection weights during training. It uses those weights to compute queries, keys and values from the current hidden states. The “bank” example illustrates a possible pattern. Nobody gives the head a written question or assigns it a fixed linguistic role.

Some architectures let several query heads share the same keys and values. This distinction matters when estimating how much state to keep during generation.

In **scaled dot-product attention**, the head scores each visible key by multiplying corresponding components of the query and key and adding the products. Scaling the result helps prevent wider vectors from producing extreme scores. **Softmax** turns the scores into nonnegative shares that sum to one. The head blends the values in those proportions. These **attention weights** depend on the input even when the projection weights are frozen.

![How context changes the hidden state for “bank”](reference/diagrams/lesson-03.svg)

Position also affects the match. **Rotary position embeddings** (RoPE) rotate components of queries and keys according to position so their comparison reflects relative distance.

#### Quiz

A head gives an earlier position a high attention weight. Does the current position receive that earlier key or its value?

**Answer.** The key helped determine the weight. The value contributes to the mixture in proportion to that weight. Even a strong match can carry little useful information.

#### Tips

Inspect values and downstream effects before treating a large attention weight as evidence that a token caused the answer.

### Feed-forward layers and residual connections

A **feed-forward network** transforms each position’s features independently after attention has mixed information across positions.

Picture one row of numbers per token and one column of weights per feature the layer will produce. Matrix multiplication of these tables mixes the input numbers into scores. A **linear layer** does this mixing and may add a learned offset called a bias. A stack of these layers with no intervening nonlinearity is equivalent to one linear layer with a bias.

An **activation function** can break that equivalence. The rectified linear unit (ReLU) passes positive scores through and sets negative ones to zero. Now a feature can switch on for one input and stay off for another.

Another activation, the sigmoid linear unit (SiLU), uses a smooth gate. It can pass a small negative signal where ReLU would output zero. A Swish-gated linear unit (SwiGLU) learns two projections. It applies SiLU to one projection and multiplies the result element by element with the other projection.

A **residual connection** adds a block’s contribution to the representation already moving through the stack. **Normalization** controls the scale of that representation. The placement of normalization varies by architecture.

Root mean square normalization (RMSNorm) rescales a token’s features using their root mean square, a measure of their typical magnitude. It can then apply a learned gain to each feature. RMSNorm skips the mean subtraction used in layer normalization.

#### Quiz

Two linear layers with biases have no nonlinear activation between them. Can they represent a mapping that a single linear layer with a bias cannot?

**Answer.** No. The two layers collapse into a single affine transformation. A nonlinear activation lets a feature respond differently to different combinations of inputs.

#### Tips

When comparing implementations, check whether normalization occurs before or after the residual addition. Matching tensor shapes will not reveal a change in order.

### Dense layers and mixtures of experts

In a **dense model**, each token uses the same feed-forward weights in a given layer. In a sparsely routed **mixture of experts** (MoE) layer, a learned router sends that token through a selected subset of feed-forward networks and combines their contributions. Each of these networks is an **expert**. It need not have a human-readable specialty. Fewer active weights per token can reduce computation while the whole collection still needs storage.

#### Quiz

A mixture-of-experts layer activates only two of its eight experts per token. Can you budget memory for just two experts?

**Answer.** No. Other tokens can select the remaining experts. All weights must be accessible, either resident on the serving devices or transferred when needed.

#### Tips

Track the busiest expert alongside the average. One overloaded destination can delay the entire batch.

## 4. Training data, splits and prediction targets

### Objective

Prepare independent **data splits** and assign valid **next-token targets** to each example.

### Curation and data leakage

A training collection, or **corpus**, determines what patterns a model gets to practice. Suppose it contains station notices, customer questions and a hundred copies of yesterday’s notice. Keeping all the copies gives that wording many more opportunities to influence updates. Curation includes checking permission to use the material, filtering broken or unsuitable records, removing unwanted duplicates and choosing a useful mix of sources, languages and examples.

**Deduplication** removes unwanted copies. **Data leakage** occurs when training or selection uses information that should have stayed hidden, such as test answers or records from the future. The **training split** drives weight updates. A **validation split** guides choices during development. A **test split** is held back for a later assessment.

If fragments of the same notice appear on both sides of a split, a good score can reflect familiarity with its wording. Group related or near-duplicate documents before assigning splits. A time-based split can be helpful when the real task is answering questions about later events.

![Preparing a fair test of station notices](reference/diagrams/lesson-04.svg)

#### Quiz

A team randomly splits individual lines from many copies of one timetable. It reports excellent results on the held-out lines. What would be a stronger test?

**Answer.** Keep copies and related revisions together, then test on entirely new timetables or on notices from a later period that reflects the intended use.

#### Tips

Track document families before splitting. Exact string matching misses revised versions of the same example.

### Teacher forcing and shifted targets

**Teacher forcing** supplies the known preceding tokens while the model predicts the next one. For the sequence `Gate opens at noon` in Lesson 2, the input token IDs are `[14, 6, 31]` and the next-token targets are `[6, 31, 9]`.

At position 1, the model reads `Gate` and predicts the token for a space followed by `opens`. At position 3, it has seen `Gate opens at` and its target is token 9, the space followed by `noon`. The complete sequence is available during training, so many positions can be scored in one pass with causal masking.

#### Quiz

At the second input position in `[14, 6, 31]`, which token is the prediction target?

**Answer.** The target is ID 31, the token that follows ID 6. Scoring ID 6 at that position would reward copying an input the model can already see.

#### Tips

Check whether the training library shifts labels internally. A second manual shift can silently train the model to predict two positions ahead.

### Padding and packing

A batch is a group of examples processed together. **Padding** adds filler positions to make lengths line up. Exclude padding positions from the loss and prevent real tokens from attending to padding.

**Packing** puts shorter examples into a longer sequence to use space efficiently. If the examples must remain independent, their attention boundaries and targets must reflect that. An end marker alone does not prevent one example from attending to the previous one. A **loss mask** separately specifies which predictions count toward the training error.

#### Quiz

Two unrelated notices share one packed sequence. Training skips the separator as a prediction target. Can the second notice still read the first?

**Answer.** Yes, if attention crosses the boundary. Isolate attention for the two spans and exclude unintended next-token targets across the join.

#### Tips

Compare the same example’s scores in isolation and in a pack, keeping its positions equivalent. Also inspect the shifted targets and loss mask at the join. The scores can match even if the last token of one notice is trained to predict the first token of the next.

## 5. From prediction loss to weight updates

### Objective

Follow **cross-entropy loss** through **backpropagation** to an optimizer step.

### Forward pass and cross-entropy loss

In a **forward pass**, the model applies its current weights to the input to compute predictions. Take the training sequence `Gate opens at noon`. After reading token 31 (the piece ending in `at`), the model produces a score for each possible next token. These raw scores are called **logits**. A softmax converts them into probabilities that sum to one.

Suppose the model gives most of the probability to a continuation meaning “night” and very little to the observed next token, ID 9 from Lesson 2.

The **loss** measures how poorly the prediction fits the target. For a single next-token target, **cross-entropy** assigns a larger penalty when the model gives the observed token a lower probability. Training combines the penalties across scored positions. Libraries can compute this loss directly from the logits for numerical stability.

#### Quiz

Two models rank the target second. One gives it 40% probability and the other 4%. Which incurs the larger cross-entropy penalty?

**Answer.** The model assigning 4% pays the larger penalty. The loss depends on the probability assigned to the observed token, even when its rank stays the same.

#### Tips

Check a few target IDs and their probabilities alongside the mean loss. Averages can hide a broken label mask.

### Gradients and the optimizer step

A **backward pass**, also called backpropagation, works back through the operations to calculate how small changes to the trainable weights would locally affect the loss. These signals are **gradients**. Computing them leaves the weights unchanged.

An **optimizer** uses the gradients to change the weights. The **learning rate** controls the size of its steps. For example, take a single weight of 0.40 with a gradient of +0.20. A simple gradient-descent optimizer with a learning rate of 0.10 subtracts 0.02, giving a new weight of 0.38.

Optimizers such as Adam also use running estimates of the gradients and their squared magnitudes, so their steps can differ from this example.

![How a next-token prediction leads to a weight update](reference/diagrams/lesson-05.svg)

#### Quiz

A weight is still 0.40 after backpropagation despite a positive gradient. Is that evidence of a failed update?

**Answer.** No. Backpropagation only computes the gradient. Check the weight after the optimizer step. In the simple example it should fall to 0.38.

#### Tips

Log the size of the actual parameter change. The learning rate alone cannot tell you how large an adaptive optimizer’s step was.

### Gradient accumulation and training progress

**Gradient accumulation** lets several small batches, called **microbatches**, contribute to one update. For example, process four small batches in turn, save their gradient contributions with the appropriate scaling, then update once and clear the accumulated gradients. This can lower peak memory compared with processing all examples at once. Unequal numbers of scored tokens require care if each token should count equally.

Repeat this process over many batches for **pretraining**, the stage that builds a base model from a broad data mixture. Check validation loss along the way. Falling training loss alongside worsening validation loss can indicate **overfitting**, where fitting the examples more closely comes at the expense of performance on unseen examples.

#### Quiz

Two microbatches contain 10 and 90 scored tokens. Should their mean losses receive equal weight if each token should count equally?

**Answer.** No. Weight the first by one tenth and the second by nine tenths, or accumulate loss sums and divide by the total number of scored tokens. Weighting the two means equally would overrepresent the shorter batch.

#### Tips

Count optimizer steps separately from backward passes when comparing learning-rate schedules across accumulation settings.

## 6. Training memory and checkpoint recovery

### Objective

Distinguish **activation checkpointing** and **mixed precision** from the **training checkpoints** needed for recovery.

### Activations and recomputation

A training run keeps more than the weights. It may keep gradients, the optimizer’s running estimates and **activations**, the temporary values produced as examples pass through the layers. Backward computation needs some of those values. A longer sequence or a larger batch can exhaust device memory even when the model itself fits comfortably.

With **activation checkpointing**, the training program can save the input to a block of layers and release intermediate values from inside the block. When backpropagation reaches that block, it reruns the needed forward operations to recover those values. This trades extra computation for lower peak memory. Smaller batches or shorter sequences can also reduce memory pressure, but shortening sequences changes the contexts the model sees.

#### Quiz

The weights fit in memory, but longer sequences exhaust it during training. How could you trade extra computation for memory while keeping the full sequence?

**Answer.** Checkpoint selected activations and recompute the omitted intermediates during backpropagation. Measure the extra step time against the memory saved.

#### Tips

Measure peak memory across the entire step. Recomputed values can shift the peak to a different layer or phase.

### Mixed precision and loss scaling

**Mixed precision** uses different number formats for different operations. FP32 means 32-bit floating point. Two common 16-bit formats are FP16 and bfloat16 (BF16). BF16 has roughly the same exponent range as FP32 but less precision. FP16 has a narrower range. Implementations may keep sensitive accumulations or optimizer state at higher precision.

**Loss scaling** magnifies the loss before the backward pass to reduce the chance that a small FP16 gradient rounds to zero. The training system removes that scale before applying the update. A faster format still needs hardware support and a check that learning remains stable.

#### Quiz

After you switch to FP16, many tiny gradients round to zero. Why could loss scaling help?

**Answer.** Scaling increases their magnitude during the backward pass so more of them remain representable. Remove the scale before updating the weights and check for overflow.

#### Tips

Unscale gradients before limiting their magnitude, a step called gradient clipping. Otherwise, a change in the loss scale also changes the effective clipping threshold.

### Training checkpoints and restart state

A durable **training checkpoint** preserves state across interruptions. At an optimizer-step boundary, save the weights, optimizer state, step number and learning-rate schedule state. If you save midway through gradient accumulation, also save the partial gradients and microbatch count or replay those microbatches after restarting. Also preserve the states of the relevant random number generators and the data loader. If the run uses dynamic loss scaling, save the scaler state as well.

Restoring just the weights can be enough for inference, but the next training update may differ from the one in an uninterrupted run. A restart test should check where the input stream resumes as well as whether the checkpoint opens.

![Two uses of the word checkpoint](reference/diagrams/lesson-06.svg)

#### Quiz

A training job fails during the backward pass. Is activation checkpointing enough to resume from the last completed optimizer step?

**Answer.** No. Activation checkpointing saves device memory during a step. Recovery after a failure requires a durable checkpoint with enough state to resume reading examples and applying updates.

#### Tips

Test a restart on the next few batches. Compare their IDs, the learning rate and the first resumed update with an uninterrupted run.

## 7. Training throughput and stability

### Objective

Use **token throughput**, batch wait times and **validation loss** to diagnose slow or unstable training.

### Data loading and token throughput

A **data loader** reads examples and assembles batches. The training loop or framework transfers them to the device as needed. A fast processor can sit idle if the next batch is still being prepared. **Prefetching** prepares a future batch while the current one is being used. It can hide part of the input wait, at the cost of holding more data in memory. Grouping similar lengths can reduce the amount of padding the device processes.

When training shifts from short notices to long documents, compare useful tokens, filler positions and time waiting for a batch. For pipeline throughput, count nonpadding input tokens per second. To measure how quickly the model processes prediction targets, count the tokens that contribute to the loss per second.

In response-only training, for example, a prompt token counts toward input throughput even though it is excluded from the loss. Reporting only examples per second makes a page-long notice count the same as a one-line notice. Reporting all padded positions as useful tokens can make wasted work look like progress.

#### Quiz

A change doubles examples per second, but each example now contains fewer useful tokens and validation loss is worse. What else must be recorded before calling it an improvement?

**Answer.** Record elapsed time, the number of nonpadding tokens and the number of scored positions. Compare quality on the same held-out examples under the same conditions. A higher example count alone cannot tell you whether the run learned more in the available time.

#### Tips

Time batch preparation, transfer and device computation separately. Check how much of the wait prefetching actually hides.

### Learning-rate schedules and gradient clipping

The **learning-rate schedule** sets the learning rate at each stage of training. During warmup, the rate starts low and rises gradually. A decay phase lowers it again.

**Gradient clipping** limits the size of gradients before the optimizer uses them. For example, norm clipping rescales the combined gradient vector when its length, or norm, exceeds a threshold. Clipping may keep one batch from causing an extreme update, but frequent clipping or a sudden loss spike deserves investigation. Check which examples were in the batch, which positions could attend to one another, which tokens counted toward the loss and whether any computed values overflowed.

![What to check when training stalls or loss spikes](reference/diagrams/lesson-07.svg)

#### Quiz

Loss spikes as warmup ends, and the gradient norm often exceeds the clipping threshold. What should you inspect before raising that threshold?

**Answer.** Check the peak learning rate, batch contents and masks. Look for numerical overflow. Compare nearby updates to see whether the spike follows a particular batch or the schedule.

#### Tips

Record the norm before clipping and the fraction of clipped steps. Post-clipping values can hide the scale of the instability.

### Training budgets and validation quality

An **epoch** is one pass through a finite training collection. A streaming run may instead use a budget of tokens or updates. Record which data revision, tokenizer and settings produced each checkpoint. To compare two runs, specify whether they processed the same number of useful tokens, ran for the same amount of time or reached the same validation quality. Those are three different comparisons.

**Validation loss** measures prediction error on a held-out development set. Plot it against both useful tokens and elapsed time. A run can reach a target sooner by processing tokens faster, learning more per token, or both.

#### Quiz

Run A reaches the target in two hours and run B in three. Run A processes twice as many scored tokens as run B. Which is more efficient?

**Answer.** A wins on elapsed time. B reaches the target with fewer tokens. To compare device-hours, you also need the number of devices. To compare costs, you need the rates you pay for them.

#### Tips

Keep the validation set and scoring masks fixed. A changed evaluation population can move the curve without changing the model.

## 8. Distributed training and model parallelism

### Objective

Choose a **parallelism strategy** by identifying what must fit on each device and what must move between devices.

### Replicated and sharded data parallelism

With **data parallelism**, workers share the example-processing workload. In replicated data parallelism, each worker holds a full copy of the model and processes a different batch. Before an ordinary synchronized update, the devices combine gradient contributions so the replicas take a consistent step. An **all-reduce** is a collective operation that combines values from all participants and returns the result to each.

With **fully sharded data parallelism** (FSDP), workers still process different examples, but parameters, gradients and optimizer state can be partitioned across them. An **all-gather** gives each worker all the parameter shards it needs for the active group of layers. During the backward pass, a **reduce-scatter** combines gradient contributions and gives each worker a different portion of the result. Each worker can then update its own shard. Sharding saves memory at the price of transfers.

#### Quiz

Four workers each have room for the active layer but run out of memory storing optimizer history for the entire model. What could help?

**Answer.** Shard the training state. Fully sharded data parallelism can distribute that history while gathering the layer weights when needed. Adding full replicas leaves the history on every worker.

#### Tips

Include temporary communication buffers and gathered weights in the peak memory estimate.

### Tensor and pipeline parallelism

**Tensor parallelism** splits work inside a layer. Devices compute pieces of the same operation and exchange partial results. **Pipeline parallelism** puts successive groups of layers on successive devices. The first group can start another small batch after passing its current result downstream. Some stages sit idle while the pipeline fills and drains. These idle intervals are called pipeline bubbles.

![Two ways GPUs can share training work](reference/diagrams/lesson-08.svg)

#### Quiz

Two workers run out of memory while processing one layer. What would tell you whether splitting the batch can help?

**Answer.** Splitting the batch across replicas can reduce the activations each worker stores. First check what occupies memory when the layer runs. Sharding can free space taken by other resident state, but a standard fully sharded setup still gathers the active module’s weights. If that layer alone exceeds device memory, split the layer itself, for example with tensor parallelism, and check the transfer cost.

#### Tips

Measure stage times separately. Increasing the number of small batches can reduce pipeline bubbles but cannot balance unequal stages.

### Context and expert parallelism

**Context parallelism** splits sequence positions across devices that exchange the information needed for attention. One implementation passes blocks of keys and values around a ring so each device can consider distant positions.

**Expert parallelism** places different experts on different devices. The model sends each token’s hidden state to the devices hosting its selected experts and returns their outputs to the originating device. This many-to-many exchange can stall if one expert gets most of the tokens. Strategies can be combined. A slow link or an unbalanced stage can consume the gain from another device.

#### Quiz

Tokens concentrate on one expert while other devices wait. Would splitting sequence positions alone correct the imbalance?

**Answer.** No. The router may still send most tokens to the same destination. Measure per-expert load and transfer time before changing placement or routing.

#### Tips

Distinguish traffic volume from synchronization delay. If all workers must wait for one overloaded expert, that expert can delay the entire step.

## 9. Prompting, fine-tuning and adapters

### Objective

Choose between **prompting**, **fine-tuning** and **continued pretraining** for a specific failure.

### Few-shot prompting and fresh evidence

**Few-shot prompting** supplies examples in the input so the model can infer the desired behavior in context. For a formatting problem, show two question–answer pairs and ask a third question. The demonstrations occupy prompt positions on every request and disappear when the app omits them.

A missing fact calls for evidence. An app can retrieve a timetable entry at request time and put it in the prompt. Even perfect examples of the response format cannot tell the model which platform changed this morning.

#### Quiz

A station changes its platform assignment every few minutes. The model already follows the required format. Which part of the system needs the new information?

**Answer.** The app needs access to the current assignment. It can retrieve that information and include it in the prompt. Updating the model repeatedly would tie a changing fact to a slow training and deployment cycle.

#### Tips

Test with the correct record already in the prompt. If that fixes the answer, inspect retrieval before investing in training.

### Supervised fine-tuning and continued pretraining

**Supervised fine-tuning** (SFT) teaches a model a desired behavior using example responses. A base model may complete a notice fluently yet fail to follow “Return the departure platform in one sentence.” Pair each request and notice with an answer in the desired style.

Training still uses next-token prediction. In response-only training, the prompt stays visible, but only the answer tokens contribute to the loss.

**Continued pretraining** serves a different need. It exposes an existing model to more next-token examples from a domain such as maintenance reports, even when the data contains no paired instructions and answers. Evaluate older capabilities as well, because further training can degrade them.

![Two kinds of adaptation data](reference/diagrams/lesson-09.svg)

#### Quiz

You have maintenance reports without labels and 500 examples of the desired reply format. Which data would you use to fix verbose answers?

**Answer.** Use the demonstrations for supervised fine-tuning. The reports can teach domain vocabulary through continued pretraining but provide no direct examples of concise replies.

#### Tips

Evaluate the base model on the same cases first. Keep a separate test for capabilities the new training might weaken.

### Full fine-tuning and low-rank adaptation

Full fine-tuning makes the base model’s parameters trainable. **Low-rank adaptation** (LoRA) freezes the base weights and trains small sets of additional parameters called **adapters**.

At a selected linear layer, one small trainable matrix projects the input into a narrow intermediate space. Another projects it back to the layer’s output size. The layer adds this correction, with a scale factor, to the output of its frozen base weights. The chosen intermediate width limits the rank of the weight update and controls how many adapter parameters must be trained.

A serving system can share the base across adapters but still needs the correct base revision and the right adapter for each request.

#### Quiz

Several railway operators want different answer styles from the same base model. How can you avoid storing a full checkpoint per style?

**Answer.** Train a low-rank adapter for each style and share the frozen base. Route each request to the matching adapter and compatible base revision.

#### Tips

Evaluate adapter switching under realistic traffic. Loading a rarely used adapter may take longer than generating the reply.

## 10. Preference learning and distillation

### Objective

Distinguish **preference learning** from **distillation** by the feedback available for training.

### Reward models and policy updates

A **preference pair** consists of two replies to the same input, one preferred over the other. A reviewer might prefer “Platform four, according to today’s notice” to a fluent guess. A collection of such pairs can also teach unintended preferences, such as a bias toward longer replies.

In one form of **reinforcement learning from human feedback** (RLHF), a reward model learns to score answers from human comparisons. The language model produces candidate replies, gets scores, and is updated to favor replies with higher expected reward.

**Proximal policy optimization** (PPO) is one way to control those policy updates. Here the **policy** is the model’s conditional probability distribution over possible next tokens. A model can learn to please the scorer without solving the task, so also test correctness on independent examples.

#### Quiz

Reward scores rise after an update, but passengers receive longer answers with more wrong platform numbers. What should you test?

**Answer.** Compare scores for equally correct short and long versions of the same answer. Then keep length similar and vary whether the platform number matches the notice. These tests separate a preference for length from sensitivity to factual errors.

#### Tips

Include short correct replies paired with polished mistakes when evaluating the scorer.

### Direct preference optimization

**Direct preference optimization** (DPO) uses chosen and rejected answers in the training objective. For each pair, compare how strongly the model favors the chosen reply over the rejected one. DPO encourages the model to increase that preference, measured as a difference in log probabilities, relative to a fixed reference model.

Standard DPO uses the recorded pairs directly without training a separate reward model or sampling fresh replies for each update. The quality and coverage of the pairs still matter.

#### Quiz

You have two replies for each prompt and a human ranking of each pair, but no reward model. Can you train from them directly?

**Answer.** Yes. Standard DPO uses the ranking and the reference model’s relative likelihoods. Each comparison should use the same prompt and evidence for both replies.

#### Tips

Audit pairs for unintended clues such as response length or formatting that reliably identify the preferred label.

### Teacher–student distillation

In **distillation**, a student model learns to imitate a teacher. It can learn from generated answers or from the teacher’s relative probabilities for possible outputs. Several plausible next tokens can provide more information than a single winning answer.

A smaller student may cost less to serve, but a teacher’s errors can transfer as well. If the student writes fluent replies but confuses platform numbers, a fluency check alone will miss the error.

![What a preference pair and a teacher prediction tell the model](reference/diagrams/lesson-10.svg)

#### Quiz

A training file contains two replies per prompt and a reviewer’s choice. Another contains a teacher’s next-token probabilities. What can the second teach that the first does not record?

**Answer.** It describes how the teacher distributes probability among alternatives at a position. The first file supplies a preference between two complete replies.

#### Tips

Test the student against ground truth as well as the teacher. Faithful imitation can reproduce a systematic mistake.

## 11. Model evaluation and selection

### Objective

Compare a candidate model with a **baseline** using task-specific errors on **held-out examples**.

### Perplexity on held-out text

**Perplexity** summarizes how much probability a model assigns to observed next tokens. Evaluate a fixed checkpoint on unseen text. If the model assigns a probability of one quarter to every observed next token, its perplexity is four. It incurs the same average prediction loss as a model choosing among four equally likely options that include the correct token.

One highly confident mistake can strongly affect the result because perplexity is the exponential of the mean negative log probability of the observed tokens. Lower perplexity means better prediction under the same tokenization, context and scoring procedure. It need not mean better task performance.

#### Quiz

Two teams report perplexity using different tokenizers on different languages. What evidence would make a selection more defensible for your station?

**Answer.** Use the same held-out station task and comparable input conditions for both models. Check actual answer quality and failure categories. The two reported perplexities alone do not establish a winner.

#### Tips

Document the context available to each scored token. Different window strides can change perplexity on the same document.

### Baselines and error analysis

A **baseline** is the result you can already achieve, perhaps with a smaller general model or a timetable lookup. Test each candidate and the baseline on the same passenger questions. A business customer may require every platform code to be machine-readable. A consumer may care most about hearing the answer before the train arrives. That changes the test even when both see the same model.

A fluent reply that names the wrong platform still fails. Make a small evaluation set with known answers, score the platform and time separately, and include ambiguous notices for which asking for clarification is appropriate. Separate common cases from rare station codes and recent schedule changes. Report results for each group to expose errors the average can hide.

![How to spot errors that an overall score can hide](reference/diagrams/lesson-11.svg)

Suppose two candidate models read the same 20 invented notices. Both answer 18 correctly. One misses two familiar station names. The other misses both notices that say a platform is closed. Equal totals hide different consequences. Examine those examples and decide which errors matter for the service.

To choose a real model, use representative data, fixed generation settings and enough examples to cover important variations. Repeatedly choosing models on the final test set turns it into development data.

#### Quiz

Two candidates both score 90%. One misses every closure notice in the sample. Can you treat them as interchangeable?

**Answer.** No. Report performance on closures separately, check how many were tested and expand the sample. A high-cost error can disqualify a model despite equal overall accuracy.

#### Tips

Set minimum scores for critical categories in advance. Choose the model on validation data. Use a fresh test set to assess the selected model against those thresholds.

### Benchmark scope and transfer

A benchmark measures performance on a defined sample of tasks. For example, Massive Multitask Language Understanding (MMLU) poses multiple-choice questions across subjects. Other tests ask for answers to multistep arithmetic problems.

HumanEval checks small code completions against tests, and SWE-bench asks for changes that resolve issues in existing repositories. An embedding benchmark such as the Massive Text Embedding Benchmark (MTEB) tests retrieval and other representation tasks.

Pairwise preferences can produce an Elo-style relative rating from wins and losses. None of these scores measures your queue time. If teams tune repeatedly to a public score, their score may rise while the underlying capability stands still. This is an example of Goodhart’s law. Keep fresh task cases and a separate performance test.

#### Quiz

An embedding model leads a retrieval benchmark. Does that establish that your assistant will answer more timetable questions correctly?

**Answer.** No. First measure whether the right notice appears among the retrieved passages. Then measure whether the generator uses that notice correctly on the same questions.

#### Tips

Record the benchmark version, prompt, scoring rule and confidence interval. A small ranking difference may disappear on a new sample.

## 12. Prefill and the KV cache

### Objective

Trace **prefill** to the first output token and identify what the **KV cache** holds at that instant.

### Prefill and causal visibility

**Prefill** processes the known prompt before generation. For `Gate opens at`, the tokenizer supplies IDs `[14, 6, 31]`. The model can process all three positions together within a layer because their inputs are known. Each position still obeys the causal mask.

For readability, the token labels here omit leading spaces. In the first attention layer, “Gate” can draw only on itself. At the third token, “at”, the model can use all three positions. Each layer passes its updated vectors to the next. The hardware can parallelize positions while preserving this dependency between layers.

#### Quiz

With all three prompt tokens on the device, can the first position use the word “opens” during prefill?

**Answer.** No. The tokens are available for parallel computation, but the mask blocks position 1 from reading position 2.

#### Tips

Check the prompt length after formatting. A short user message can trigger substantial prefill if the application includes a long history.

### First-token selection

At the end of prefill, the **output layer** converts the final prompt position’s hidden state into a score, or **logit**, for each candidate next token. Here that position contains ID 31. Suppose the generation software selects token ID 9 using those scores. This is the token for a space followed by `noon`. The service can now return the first output token.

The **key-value cache** (KV cache) already holds the keys and values each attention layer computed for the three prompt positions in `Gate opens at`. The newly selected “noon” will be processed as input on the next model step if generation continues.

![What prefill caches and how the first reply token is chosen](reference/diagrams/lesson-12.svg)

#### Quiz

Pause just after the software selects ID 9 for “noon”. Does the cache already contain keys and values for this token? What about ID 31 for “at”?

**Answer.** No. The software has selected ID 9, but the model will compute its keys and values only if it processes that token on the next step. For the last prompt token, ID 31, each attention layer has already produced its own key and value during prefill.

#### Tips

Capture cache length and the selected token at the same step boundary. Logs taken on opposite sides of a model call can differ by one position.

### Keys and values in the KV cache

The **KV cache** saves what later positions can reuse from earlier ones. In a standard causal transformer, each attention layer stores one key and one value per processed position for each key-value head.

Follow one attention head as it processes “noon” on the next call. The **query (Q)** represents the information this position needs. Imagine the head looking for the event that happens at noon. The **key (K)** at “opens” can match that query. The corresponding **value (V)** carries information about the opening event into the new representation of “noon”. The head combines contributions from all visible positions, including the new one.

In the figure, the first three rows use cached keys and values. The last row uses the new key and value for “noon”. The query matches the key at “opens” most strongly, giving that position’s value half the weight in the blend. The percentages illustrate one possible set of attention weights for this query. Only the new key and value join the cache.

![How one query uses cached keys and values](reference/diagrams/query-and-cache.svg)

The query at “opens” was used to update that position. Later tokens bring their own queries. They can reuse the old keys and values because the causal mask prevents later tokens from changing earlier hidden states. Even identical token IDs can have different cached features when their preceding contexts differ.

#### Quiz

Two requests end with the same three words but begin with different instructions. Is it safe to copy those three words’ cached keys and values between requests?

**Answer.** No. Earlier instructions can affect the words’ hidden states and therefore their keys and values in later layers. Matching the final IDs alone cannot establish equivalence.

#### Tips

When debugging cache growth, count processed positions and key-value heads at each layer. Using the number of query heads alone can overstate memory use.

### Training, prefill and decode on the same tokens

All three computations obey the same causal rule. They differ in where the next token comes from and which intermediate results the system keeps.

- **Training.** In `Gate opens at noon`, the data supplies IDs `[6, 31, 9]` as the next-token targets for input IDs `[14, 6, 31]`. Many positions can run through a layer together. The position for “at” must predict “noon” without seeing it. The loss measures prediction error. The backward pass computes gradients, and the optimizer updates the trainable weights. Training can retain intermediate results for the backward pass or recompute them. An ordinary teacher-forced batch needs no persistent generation cache.
- **Prefill.** Consider the three-token prompt that ends with “at” again. All three input positions are known. They can run together under the same mask, still moving through the layers in order. Each attention layer saves keys and values for those three positions. The model uses the last position’s hidden state to score candidates for the first reply token. There is no target answer, backward pass or weight update in this request.
- **Decode.** The selected token is “noon” in this example. Only now is the next input known. Each attention head compares its new query with the cached keys and the new token’s key, then blends the corresponding values. Earlier queries have already done their job. Saving them would not help this new query. The model scores possible continuations. The sequence grows while the weights stay fixed.

#### Quiz

In a teacher-forced training batch, does a wrong prediction for “opens” change the input used to predict “at”? What about generation?

**Answer.** No. Training still supplies the recorded token “opens” as input. During ordinary generation, the selected token becomes the next input, so a different selection changes the following context.

#### Tips

Distinguish a training activation kept for backpropagation from a cached value retained for future tokens. An activation can be released after its last use in the backward pass. A cached value may still be needed many decode steps later.

## 13. Autoregressive decoding and streaming

### Objective

Predict how many **decode steps** a reply requires and when a **streaming** client can display it.

### The decode loop and stopping rules

**Decode** continues a single sequence by taking the token just selected and running it through the model at the next position. Suppose the generation software selects ID 9 for “noon” from the prefill scores. The first decode step uses that ID as input.

At each attention layer, the hidden state for token 9 supplies that layer’s new query, key and value. Its query can consult the saved keys and values for “Gate opens at” and its own key and value. The cache now includes token 9. The model scores possible continuations at this new position. The generation software might select a period as the next token.

The period now appears in the output. Its own key and value enter each layer’s cache only when the model reads the period on a subsequent step. The resulting scores might lead to an end-of-sequence token.

Generation can stop when the software selects an end-of-sequence token, detects a stop sequence or reaches the output limit. In a basic autoregressive model, each next position depends on which token was actually selected at the preceding one.

![What goes in and what comes out at each step](reference/diagrams/lesson-13.svg)

Without a cache, the model could process the full growing text again at each step. In causal attention, the earlier positions cannot see the newly appended token, so their previously computed keys and values remain valid when the model and position settings stay the same. Reusing them saves repeated work. The new position still has to read the relevant cached keys and values and pass through all the layers.

#### Quiz

Two runs receive the same prompt and generate 5 and 20 tokens, respectively. Both counts include any end-of-sequence token. With one token selected per step, how much extra work does the longer reply require?

**Answer.** Both runs can obtain the first token from prefill. To generate their remaining tokens, the short run needs 4 decode steps and the long run needs 19. The 15 additional steps extend the answer. With the same prompt and cache state, both runs do the same prefill work.

#### Tips

Log the actual stop reason. A reply cut off by the output budget can look like a model that forgot the last step.

### Visible output and reasoning tokens

When a service **streams**, it returns parts of the reply as they become available. The user can start reading while generation continues.

To display the result, the server **detokenizes** the selected IDs using the matching tokenizer. One ID might contribute a space and part of a word. Some byte sequences need another piece before a complete character can be displayed. A stream event can therefore contain several tokens.

Some models also generate internal **reasoning tokens** before or between visible outputs. This work can consume the generation budget and affect latency even when the displayed answer is short. Accounting conventions vary by provider.

#### Quiz

A client receives three chunks containing one sentence. Can you infer that the model ran three decode steps?

**Answer.** No. Chunks may combine tokens, some tokens may form only part of a character, and some generation may be invisible. Compare the service’s token counts with client event timestamps.

#### Tips

Measure time to the first usable content. An empty event, a role marker or a connection handshake can arrive much earlier.

## 14. Long-context attention and memory

### Objective

Separate **attention work**, memory traffic and **cache size** when comparing long-context designs.

### Attention cost during prefill and decode

**Full causal attention** compares each query with keys at its own and all earlier positions. Four prompt positions allow ten query–key pairs per head. Eight allow 36. For long prompts, doubling the length roughly quadruples the number of pairs in prefill.

A cached decode step adds just one query per head. After an eight-token prompt, it sees nine positions including itself. Each new step still reads prior keys and values. Retaining more positions also uses more cache space per active request. Pair counts describe one part of the work and cannot predict total latency alone.

#### Quiz

A system doubles prompt length. Should you forecast four times the latency for every later decode step?

**Answer.** No. Full-attention prefill considers roughly four times as many pairs for long prompts. A single new query reads roughly twice as many cached positions at the start of decode. Other operations also contribute to latency.

#### Tips

Profile prefill and decode separately at several lengths. Record peak temporary memory and persistent cache bytes independently.

### FlashAttention and sliding windows

**FlashAttention** changes how attention is computed. It works on tiles small enough to reuse in fast on-chip memory and combines partial results. This avoids writing a large intermediate table of attention scores out to slower device memory. With the same causal mask, every previously visible position remains accessible, even a timetable entry near the start of a long prompt.

**Sliding-window attention** changes the pattern of access. Each position directly sees only a bounded recent span within such a layer. Stacking layers can carry information farther, and some architectures mix local and global layers. Whether an old fact can still affect a later answer depends on that design. Dropping the oldest cache entries arbitrarily in a model trained for full attention can change its answers.

![Full attention in tiles and attention through a sliding window](reference/diagrams/lesson-14.svg)

At position four, tiled full attention can still read positions one through four. A two-token window that includes the current token reads positions three and four directly.

#### Quiz

A vendor says its attention kernel, the device program that carries out the calculation, uses less temporary memory while every allowed earlier position still contributes. Another model drops direct access to positions outside a recent span. Which mechanism matches each?

**Answer.** Tiling can reduce intermediate storage for full attention. A sliding window changes which positions are directly available in that layer.

#### Tips

Test facts near both ends of a document when changing the window. A local answer can remain fluent even after distant evidence becomes inaccessible.

### Shared heads and compressed keys and values

In **multi-head attention**, each query head conventionally has its own key and value head. **Grouped-query attention** (GQA) lets several query heads share a key and value head. **Multi-query attention** (MQA) shares one key and value head among all query heads in the layer. Fewer distinct keys and values per position reduce cache size. The model architecture determines which sharing pattern is appropriate.

**Multi-head latent attention** (MLA) compresses information used for keys and values into a smaller learned representation per position. A model can also retain separate position information. This changes the stored representation, whereas sharing heads changes how many distinct records there are.

#### Quiz

A layer has 32 query heads and eight key-value heads. Compared with 32 separate key-value heads of the same width and precision, how much key-value storage does it need?

**Answer.** One quarter as much for those vectors. Four query heads share each key-value head. The layer still computes 32 queries per token.

#### Tips

Read the key-value head count and dimensions from the actual architecture. For latent attention, inspect the stored layout directly.

### Position encoding and sparse attention

**Position encoding** helps a model distinguish where evidence occurs. Rotary position embeddings (RoPE) give queries and keys information about distance. Another position scheme, Attention with Linear Biases (ALiBi), adjusts attention scores according to distance. A different position rule can help a model handle longer inputs. Raising a runtime limit alone gives no evidence that the trained model can use information reliably at that distance.

**Sparse attention** restricts which pairs interact. In Longformer, ordinary positions attend to nearby tokens and all global tokens. Global tokens attend to the entire document. Reformer uses similarity-based buckets to reduce the search for relevant positions. Its reversible layers address a separate training cost by reconstructing intermediate activations during the backward pass. These are architecture choices that require a compatible model.

#### Quiz

A server now accepts twice as many tokens. How would you check whether the model actually uses the extra context?

**Answer.** Hold the question constant, move the required fact across the longer input and score retrieval and reasoning accuracy at each distance. Include distractors and compare with the shorter setting.

#### Tips

Keep distance and absolute position separate in the evaluation. Moving both at once makes failures harder to explain.

### Running state and hybrid attention

A **state-space model** such as Mamba updates a compact running state as each token arrives. Some **linear attention** designs also accumulate a summary that a later query can read without revisiting every earlier key. A compressive transformer can instead retain recent positions in detail and combine older ones into coarser memories.

A **gate** learns how strongly a signal contributes. Gating an attention output alone need not reduce the number of comparisons. **Hybrid models** can interleave layers that maintain a running state with layers that still use full attention. For instance, Qwen3-Next combines Gated DeltaNet layers that update a running state with gated attention layers that can read the full preceding context.

#### Quiz

A hybrid model uses a fixed-size state in most layers. Can you assume that inference memory is independent of sequence length?

**Answer.** No. The remaining full-attention layers can still accumulate key-value entries per position. Account for each layer type separately.

#### Tips

Probe distant facts and repeated corrections. A compact summary can preserve a topic while losing the exact revision that matters.

## 15. KV cache paging, reuse and routing

### Objective

Decide which **KV cache blocks** a request can reuse and whether fetching them saves time.

### Paged allocation and fragmentation

A **paged cache** divides key-value storage into fixed-size blocks. A table maps each request’s consecutive token ranges to physical blocks that can be scattered across device memory. **PagedAttention** uses this mapping when reading keys and values.

A request acquires another block when it fills its current one and needs space for the next position. This avoids reserving a contiguous region for its maximum possible length. The last block can still have unused slots.

#### Quiz

Each block holds 16 positions. A request has processed 33 tokens and shares no blocks. How many blocks does it occupy?

**Answer.** Three blocks. The first two are full. The third holds one position and has 15 slots available for that request.

#### Tips

Measure both free blocks and unused slots inside allocated blocks. Smaller blocks reduce waste but increase bookkeeping.

### Exact prefix caching

**Prefix caching** reuses saved state when two prompts start with the same token IDs. Two passengers ask “Can I take a bike?” and “Are dogs allowed?” Suppose the formatted prompts share exactly 33 tokens of station rules, then diverge at the first token of each question.

With 16-token blocks, an engine that shares only complete blocks can reuse the first 32 tokens if those blocks are still cached. It must process the last token of the rules and the new question, then generate the answer. Reuse also requires compatible model revisions, adapters, positions, other inputs and access policies.

![Which cached prompt blocks can two questions share?](reference/diagrams/lesson-15.svg)

A passage placed after two different questions can have different hidden states. Research methods such as CacheBlend reuse segments with selective recomputation to account for changed neighbors. Evaluate answer quality separately for this approximation.

#### Quiz

A new ticket number appears before the long station rules in every prompt. Why might a prefix cache save little even if the rules are always identical?

**Answer.** The shared prefix ends at the first token mismatch. The later rules occur in a different preceding context, so their cached states cannot simply be substituted.

#### Tips

Compare the actual token IDs up to the first mismatch. A timestamp, role marker or extra space can invalidate a large reusable prefix.

### Eviction, offload and cache-aware routing

A cache is finite. **Eviction** frees a block for other work. **Offload** moves eligible state to a slower tier such as host memory, from which it can later be restored.

On a busy worker, recently used blocks may stay in GPU memory. Reusable blocks can spill to CPU memory, then to solid-state storage if the engine supports it. Moving a block frees space on the faster tier but adds a delay if the block must be restored.

Suppose an exact prefix saves 40 milliseconds of prefill, but fetching it would take 60 milliseconds while the GPU is free. Recomputing it would be faster in this example. A cache-aware router weighs locality against the queue and can also favor a worker that has the requested adapter loaded.

#### Quiz

A warm worker saves 40 ms of prefill but has a queueing delay 70 ms longer than that of a cold worker. Which should receive the request if all else is equal?

**Answer.** The cold worker. It spends 40 ms recomputing the prefix but avoids 70 ms of extra waiting, a net advantage of 30 ms.

#### Tips

Track saved prefill time by prefix length, alongside restore time and queue delay. A high hit rate on short prefixes may save little.

## 16. Token sampling and constrained generation

### Objective

Choose a **decoding strategy** and identify which output constraints still require validation.

### Greedy selection, sampling and temperature

A **greedy** rule chooses the token with the highest allowed score. With **sampling**, the generation software instead draws a token according to its probability. It can first divide the logits by a positive **temperature**, then use **softmax** to convert those scores into probabilities. A lower temperature concentrates probability on the highest-scoring choices. A higher temperature spreads probability more evenly.

Suppose only three continuations are allowed after `Gate opens at`. At the chosen temperature, the tokens for `noon`, `dawn` and `six` have probabilities of 60%, 25% and 15%. These labels omit the leading spaces. Greedy selection returns `noon`. Across many sampled runs at these settings, all three continuations can appear even though the model weights and prompt are identical.

#### Quiz

A model keeps returning different times with an unchanged prompt and checkpoint. Which generation setting would you check first?

**Answer.** Check whether it samples. Greedy selection picks the highest allowed score. Sampling can select different candidates from the same distribution, especially at higher temperatures.

#### Tips

Save the generation settings with your evaluation. Even a fixed seed may give different samples when the execution environment changes.

### Top-k, top-p and beam search

**Top-k** sampling keeps a fixed number of the highest-scoring candidates. **Top-p**, or nucleus sampling, ranks candidates by probability and keeps the smallest set of leading candidates whose probabilities sum to at least the threshold. It then rescales those probabilities to sum to one and samples from that set. In the example, a top-k setting of 2 keeps `noon` and `dawn`. Top-p of 90% needs all three, because the first two account for only 85%. With a sharply peaked distribution, top-p might keep just one token.

![Two filters on the same ranked candidates](reference/diagrams/lesson-16.svg)

**Beam search** keeps several promising partial sequences alive and compares their continuations over steps. The extra search costs computation, and the sequence score can still favor a poor answer.

#### Quiz

With probabilities of 60%, 25% and 15%, which choices survive top-p at 80%? How would greedy selection differ?

**Answer.** The first two reach 85%, so sampling can return either after renormalization. Greedy selection returns the 60% candidate every time the scores remain the same.

#### Tips

Change one filter at a time. If top-k already drops a token, a later top-p filter cannot restore it.

### Structured outputs and factual validation

**Constrained generation** removes candidates that cannot continue a permitted pattern. Suppose the application requires a record with fields for station and platform. For a JavaScript Object Notation (JSON) record, a schema specifies the required fields and their types. A decoder that supports those constraints can rule out invalid continuations at each step. The result may have exactly the right structure and still give the wrong platform. Validate the structure against the schema and the platform assignment against the timetable.

A **logit bias** raises or lowers selected token scores before choosing a token. It can encourage a station name, but gives no assurance that the name is correct.

#### Quiz

A generated record passes its schema and contains platform 6. Can the application safely display it as the current assignment?

**Answer.** No. Check the train, station, date and platform against the current source. A schema can enforce the type of the field while accepting an outdated number.

#### Tips

Test interrupted generations and refusals as well as valid completions. A truncated record may never reach a valid final state.

### Tool calls and application control

**Function calling** lets a model propose an operation for the application to perform. The structured request is a **tool call**. For example, the model might request a timetable lookup for a station and date. The application checks the arguments, performs an allowed lookup, and returns the result as input to another model call.

An **agent** can repeat this cycle to complete a task. Measure the wait for the whole chain. Three fast model calls separated by two slow lookups can still miss a passenger’s deadline.

#### Quiz

The model returns a valid timetable lookup request. Has the passenger’s platform been verified yet?

**Answer.** No. The application must authorize the operation, validate the arguments, execute the lookup and check its result. The generated request is only a proposal.

#### Tips

Budget time for the entire tool loop and cap repeated calls. Track tool failures separately from model errors.

## 17. Speculative decoding and draft verification

### Objective

Predict which tokens survive **speculative decoding** and when drafting can reduce latency.

### Draft proposals and target verification

**Speculative decoding** asks a cheaper proposer to draft a few tokens, then lets the target model check several proposed positions in one pass. This is possible because the draft supplies candidate inputs for positions that would otherwise be unknown. Only the part that passes the verification rule can advance the sequence as proposed.

Suppose a draft proposes three tokens for “noon on Sunday” and the target uses greedy selection. The target agrees with “noon” but would choose “today” next. Keep “noon” and append “today”. Discard “Sunday” because the target scored it after “on”. The next step must use the corrected prefix “noon today”.

![Why greedy draft verification stops at the first mismatch](reference/diagrams/lesson-17.svg)

#### Quiz

The target rejects the second token of a three-token greedy draft. Can you keep the third if it looks plausible?

**Answer.** No. Its score came from a context containing the rejected token. Continue from the accepted prefix and the target’s replacement.

#### Tips

Test greedy verification against the target alone with identical tokenization, stop rules and tie handling.

### Exact speculative sampling

**Exact speculative sampling** aims to preserve the target’s probability distribution. A draft can overproduce a likely word. Accepting every plausible proposal would then give that word too much probability.

With sampling, an exact verifier compares each draft token’s probability under the draft and target models. If the draft assigns a token 40% probability and the target assigns it 20%, the verifier accepts that proposal half the time. It always accepts a proposed token when its target probability is at least its draft probability.

At the first rejection, discard the rejected token and the rest of the draft. For each possible replacement, keep only the amount by which its target probability exceeds its draft probability. Rescale those amounts to sum to one and sample the replacement. If all proposals pass, the target’s final scores can supply one extra token.

This preserves the target’s sampling distribution across runs. Individual sampled replies can differ. Other acceptance policies can trade quality for speed.

#### Quiz

Two sampled replies differ with speculation enabled and disabled. Does that prove the verifier is biased?

**Answer.** No. Exactness concerns the distribution of outputs. Test many draws on controlled examples with known target probabilities and account for statistical variation.

#### Tips

Verify that draft and target probabilities include the intended sampling transformations. Comparing raw scores after filtering can give the wrong acceptance rule.

### Drafting methods and acceptance rate

A **proposer** can be a smaller model or a method that exploits repeated text. An **n-gram** proposer finds a recent sequence in the input and suggests the tokens that followed it. Lookahead decoding builds candidate continuations through parallel guesses.

**Medusa** adds prediction heads that propose a tree of possible continuations. The target can check branches together with a mask that lets each candidate attend to the shared prefix, its own ancestors and itself. Candidates on sibling branches cannot see each other.

**EAGLE** (Extrapolation Algorithm for Greater Language-model Efficiency) uses intermediate features from the target model and token information to draft continuations. EAGLE-2 uses confidence to grow more promising branches. EAGLE-3 combines features from several layers and trains the drafter to handle its own earlier predictions. These approaches differ in training, memory needs and verification policy. A cache for the original prompt and a proposer address different costs.

The **draft acceptance rate** is the fraction of proposed tokens that the target accepts. Accepting two of four gives 50%. Count the target’s own corrections separately.

Consider copying repeated timetable boilerplate versus writing a novel explanation of a delay. A cheap proposer may predict long stretches of the boilerplate correctly. If the target rejects early on most novel sentences, draft computation, verification and extra memory can outweigh saved steps. Measure accepted tokens per verification and end-to-end timing under representative concurrency.

#### Quiz

A team doubles its draft length but keeps only the first draft token on most steps. Why might responses take longer?

**Answer.** The team pays for proposing and checking extra tokens that rarely survive verification. Acceptance, proposer cost and the target’s batch capacity all affect the result.

#### Tips

Measure accepted tokens per target pass and total time per completed request. A good acceptance rate can coexist with a slow proposer.

## 18. GPU memory, bandwidth and compute limits

### Objective

Estimate a **GPU memory budget** and diagnose whether memory traffic or arithmetic limits a model step.

### Capacity, bandwidth and compute throughput

**Capacity** is the amount of storage available. **Bandwidth** is how much data a path can carry in a given time. **Compute throughput** is how much arithmetic the device can carry out in that time. A device can have ample space and still spend most of a step waiting for data.

During prefill, many known positions can use the same weights, so the device can perform more arithmetic per byte of weights it reads. During single-request decode, a dense model may read a large share of its weights for each new token, making memory bandwidth important. Longer histories add cache reads. Larger batches reuse weights across more sequences. The actual limit depends on shapes, hardware and the implementation. A device’s advertised peak arithmetic rate cannot tell you which limit applies.

![Memory capacity and time per model step](reference/diagrams/lesson-18.svg)

#### Quiz

A model fits comfortably, but profiling shows that decode spends most of its time reading weights. Would extra memory capacity alone solve the problem?

**Answer.** No. Try reducing the number of bytes read, increasing reuse across requests or using a higher-bandwidth path. Measure the result at the intended batch size.

#### Tips

Check the limiting phase before comparing peak specifications. Improving decode can leave a long prefill untouched.

### GPU execution and memory hierarchy

A **kernel** is a program that runs on an accelerator. A matrix multiplication kernel can load a small tile of weights once and use it for several input rows. A general matrix multiplication (GEMM) can therefore make better use of a graphics processing unit (GPU) than a series of separate matrix–vector multiplications.

On an NVIDIA GPU, a **thread** handles a small part of this work. Groups of 32 threads called warps execute on a **streaming multiprocessor** (SM). General arithmetic units, often called CUDA cores, handle many individual operations. Tensor Cores handle supported matrix tiles, and special function units (SFUs) handle certain functions such as approximate reciprocals or exponentials. Matching the shape and number format to the available units matters.

Registers hold a thread’s immediate operands. Shared memory lets cooperating threads reuse tiles. Hardware caches keep recent data close to the compute units. Each SM has a local L1 cache. The L2 cache serves the entire GPU. Some designs also have an L0 instruction cache. These on-chip resources use fast static random-access memory (SRAM).

Large allocations live in device memory, often called video RAM (VRAM). Many data-center GPUs use high-bandwidth memory (HBM), a type of stacked dynamic random-access memory (DRAM). NVIDIA’s H200 uses HBM3e and its Rubin GPU uses HBM4. The L40S uses the sixth generation of graphics double data rate memory (GDDR6). Check capacity to see what fits and bandwidth to estimate how fast the device can read it.

#### Quiz

Why might a batch of eight inputs finish faster than eight independent executions on the same device?

**Answer.** A kernel can reuse one weight tile across multiple rows and keep more arithmetic units active. Independent calls may load that tile repeatedly and incur more launch overhead.

#### Tips

Inspect actual memory transfers. A larger batch helps only to the extent that the kernel can exploit the extra rows.

### Arithmetic intensity and the roofline model

**Arithmetic intensity** is the work done per byte transferred across a chosen memory boundary. A **roofline model** compares this with the balance between the device’s peak arithmetic rate and bandwidth.

Suppose a device can perform 100 trillion floating-point operations per second (100 TFLOP/s) and move one trillion bytes per second (1 TB/s). To reach its arithmetic peak, it must perform at least 100 operations per byte transferred. A kernel doing 20 operations per byte could reach at most 20 TFLOP/s over that path, even with perfect overlap.

Beyond 100 operations per byte, arithmetic sets the lower ceiling in this simplified model. Either way, synchronization, small shapes and launch delays may keep actual performance far below the ceiling.

Match the advertised peak to the operation, precision and layout. One quadrillion floating-point operations per second (1 PFLOP/s) equals 1,000 TFLOP/s. Even after converting units, an FP8 peak tells you little about the speed of a kernel using 64-bit floating point (FP64). A two-out-of-four sparse kernel can skip two missing contributions in each group of four. A dense kernel cannot claim that sparse peak.

#### Quiz

On this device, one kernel performs 20 operations per byte and another performs 200. Which stands to gain more from doubling bandwidth alone?

**Answer.** The first is limited by bandwidth in this model. The second has enough arithmetic per byte for compute to set its upper bound. Profile both to check whether other stalls dominate.

#### Tips

Match the byte counter to the bandwidth ceiling. Traffic to an on-chip cache cannot be compared directly with a device-memory bandwidth figure.

### Weight and KV cache budgets

A **device memory budget** accounts for weights, working space and request state. Here GB means decimal gigabytes. There are eight bits in a byte, so sixteen-bit floating-point (FP16) weights use two bytes each. Eight billion such parameters occupy about 16 GB for weights alone.

Storing those same eight billion weights in eight-bit floating point (FP8) takes about 8 GB before scales and other metadata. On suitable hardware, those saved bytes may leave room for more active histories. Test timing and answer quality before accepting the conversion.

On an illustrative 80 GB GPU, a different model with 60 GB of resident weights leaves 20 GB. Suppose activations, kernel workspace, temporary buffers, communication buffers and runtime reserves together occupy 6 GB during the busiest step. That leaves at most 14 GB for cache blocks under those assumptions.

![How an 80 GB worker divides its memory](reference/diagrams/memory-budget.svg)

Each cached token consumes space in every participating attention layer. Take 32 layers with eight key-value heads each. A key contains 128 two-byte numbers, or 256 bytes. In this example, the corresponding value has the same width and takes another 256 bytes. That is 512 bytes per head, 4,096 bytes per layer and 131,072 bytes per position across all layers. A 4,096-token history uses 512 mebibytes (MiB) before rounding and metadata. One MiB is 1,048,576 bytes.

Return to the 14 GB budget above. One request with a long history can occupy as many blocks as several short conversations. Suppose each active request needs 2 GB of private blocks. Seven requests would fill the 14 GB. If each request needs 3 GB, only four fit at once, leaving 2 GB free. Shared prefixes, the model’s KV heads, block rounding and engine reservations change the numbers.

A scheduler can use free blocks and expected growth to decide which request to admit. A pool can be reserved at startup even while most blocks are unused. Measure occupancy inside the pool as well as allocated GPU memory. If there is no space for the next allocation, the runtime can report an **out-of-memory** (OOM) error.

#### Quiz

Only 4 GB of cache is free. Can you reserve space for two concurrent requests that each need 3 GB of private blocks without preemption or offload?

**Answer.** No. Together they need 6 GB. If both need their full allocation at once, admit at most one and queue the other. Reserve room for existing sequences to grow.

#### Tips

Distinguish allocated pool size from occupied blocks. A process can reserve most device memory while the cache still has ample free slots.

### Accelerator families and interconnects

An **instance** is a provisioned machine with a particular combination of host processors, memory, accelerators, storage and links. A multi-GPU node has multiple physical devices.

A central processing unit (CPU) runs host code and can also run a model. A discrete GPU communicates with the host over a link such as Peripheral Component Interconnect Express (PCIe). Multi-Instance GPU (MIG) partitions a supported GPU’s compute and memory. A small transcription workload may fit one partition. A large model may need several whole GPUs exchanging results.

Ampere (A100), Ada Lovelace (L4 or L40S), Hopper (H100 or H200) and Blackwell (B200, with B300 in Blackwell Ultra) identify NVIDIA architecture families and products. Look up the exact device’s available memory, bandwidth, supported arithmetic and links. H200 adds memory capacity and bandwidth within the Hopper family. Blackwell adds support for lower-precision block-scaled matrix work.

A Grace Hopper (GH200) superchip pairs a Grace CPU with one Hopper GPU. A Grace Blackwell (GB200) superchip pairs a Grace CPU with two Blackwell GPUs. In NVIDIA’s Vera Rubin platform, Vera is the CPU and Rubin is the GPU. A roadmap entry such as Feynman tells you what a vendor plans. You still need measurements on a specific configuration to predict application latency.

A PCIe card and an SXM module are different physical options. SXM systems can offer different power and interconnect configurations. NVLink carries data between supported devices. NVSwitch connects multiple NVLink endpoints into a fabric. An NVL72 system connects 72 GPUs in one such domain. To split a layer, verify the links between the exact devices you will use.

#### Quiz

Two machines advertise the same GPU count. Can you assume the same performance for a layer split across all devices?

**Answer.** No. Check the exact memory capacity, device topology, bandwidth and communication paths. A slow path between a pair of GPUs can dominate synchronization.

#### Tips

Measure transfers between the actual devices assigned to the job. A peak link rating says little about contention or a path crossing hosts.

### Alternative accelerators and on-device inference

An AMD Instinct GPU or a purpose-built chip such as Google’s tensor processing unit (TPU) or AWS Inferentia needs its own supported software. Dataflow and wafer-scale accelerators can arrange computing units and memory differently, which changes the cost of moving data.

On a laptop or phone, the CPU and accelerator may share physical memory. Running locally can keep inputs on the device and remove a network round trip, provided the application also keeps processing local. Sustained power, shared capacity, supported operators and thermal throttling can matter more than a short benchmark.

#### Quiz

A phone runs one prompt quickly but slows down after several minutes. What test would distinguish sustained performance from a fast start?

**Answer.** Replay a steady workload long enough to observe temperature, clock speed, memory use and latency over time. Check which operations fall back to the CPU.

#### Tips

Test with the actual device runtime and other applications active. Shared memory advertised for the system may be unavailable to the model.

## 19. Quantization, rounding and clipping

### Objective

Reconstruct a **quantized weight** and explain which distinctions rounding or clipping can erase.

### Integer codes, scales and zero points

**Quantization** represents numbers using a smaller set of allowed values. In a uniform integer scheme, the **zero point** is the code for zero and the **scale** is the distance between adjacent represented values. **Dequantization** subtracts the zero point from a code and multiplies the result by the scale.

Suppose four-bit codes share a scale of 0.1 and a zero point of 0. Weights of 0.43 and 0.39 both round to code 4. Dequantizing either code gives 0.4. With a scale of 0.2 and the same zero point, code 4 would represent 0.8. Fewer bits per weight can reduce memory traffic, though scales and temporary buffers still take space.

![Reading a rounded value](reference/diagrams/lesson-19.svg)

#### Quiz

A converter gives two weights the same code. Can you conclude that their reconstructed values are equal or recover which original was larger?

**Answer.** Check their scales and zero points first. If those match, both reconstruct to the same value and the codes cannot tell you which original was larger.

#### Tips

Keep the full-precision checkpoint for new conversions. Repeated conversion from an already rounded file can compound errors.

### Range, resolution and clipping

A four-bit code has 16 possible patterns. Choosing a range determines how finely those codes can distinguish nearby values. If the allowed span is very wide, nearby small weights may fall on the same representative value. If the span is narrow, extreme values fall outside it and may be **clipped** to the nearest endpoint.

**Symmetric** integer schemes typically use a range centered on zero. **Asymmetric** schemes can shift the range to fit values concentrated on one side. Neither choice can preserve every input.

#### Quiz

One extreme weight forces most small weights to round to zero. Would narrowing the represented range fix every error?

**Answer.** No. A narrower range can distinguish more small weights, but it can also clip the extreme weight. Compare layer outputs and downstream accuracy under both choices.

#### Tips

Plot the fraction of clipped values and the fraction rounded to zero separately. Either can explain lost accuracy.

## 20. Quantization targets, scale groups and calibration

### Objective

Choose **what to quantize** and how to **calibrate** it for the intended workload.

### Weight, activation and KV cache precision

**Weights** are learned parameters and stay fixed during ordinary serving. **Activations** are intermediate values that depend on the current input. The **key-value cache** holds attention state for a growing sequence.

Weight-only quantization reduces storage and can reduce memory traffic. Quantizing activations changes how intermediate values are represented. Quantizing the cache can increase the number of long histories that fit while adding conversion work and possible attention error. A smaller model download says little about the cache cost of a long conversation.

#### Quiz

A model fits, but long conversations fill memory as new tokens arrive. Which target would you inspect before changing the weight format a second time?

**Answer.** Inspect cache occupancy and the precision of cached keys and values. Lowering cache precision can free space for more tokens. Check attention-sensitive tasks and token timing after conversion.

#### Tips

Report checkpoint size, peak working memory and cache bytes per token separately. Each responds to a different precision choice.

### Per-tensor, per-channel and groupwise scales

A **scale group** is a set of values that share a quantization scale. Per-tensor scaling uses one scale for an entire **tensor**, an array of numbers. A single unusually large weight, or **outlier**, can force a choice. Cover its full range and the remaining weights get coarser steps. Use a narrower range and the outlier may be clipped.

Per-channel scaling assigns one scale to each channel, such as one output feature of a linear layer. Groupwise scaling can divide each channel into smaller blocks with their own scales. The outlier then affects only its block. More scales take up space and can add work for the kernel.

![How one outlier affects shared and groupwise scales](reference/diagrams/lesson-20.svg)

#### Quiz

One output channel has weights ten times larger than the rest. How could you reduce rounding errors in the other channels without adding bits to every weight?

**Answer.** Give each output channel its own scale. The large channel can keep its range while the others use smaller steps. Verify the extra metadata and kernel cost.

#### Tips

Check which axis a converter calls a channel. A transposed weight matrix can make two apparently identical settings group different numbers.

### Calibration and runtime scaling

**Calibration** runs representative inputs through the model to learn about the values encountered during use. Activation ranges from short English notices might be poor guides for long multilingual tables. Include rare inputs on which mistakes are costly.

Static activation quantization uses scales and zero points chosen before inference. Dynamic quantization computes some or all of them at runtime, adapting to the current values at the cost of extra computation. Some weight-only conversions can select scales from the weights without a calibration dataset.

#### Quiz

A conversion calibrated on short English prompts fails on long multilingual tables. What would you change before abandoning the format?

**Answer.** Recalibrate with representative lengths, languages and table structures. Evaluate on separate examples. If ranges still vary widely, test runtime scaling and measure its cost.

#### Tips

Log ranges by layer and workload. A single aggregate histogram can conceal one layer that repeatedly saturates.

## 21. Quantization methods and pruning

### Objective

Choose a **quantization method** or **pruning** strategy and test its effect on critical outputs.

### Post-training quantization methods

**Post-training quantization** (PTQ) converts a model after training. For a simple baseline, round each weight to the nearest value its group can represent. The rounded weights can change a layer’s outputs. Whether that matters depends partly on the inputs that reach the layer. A small rounding error in a weight used by a very large activation can influence the output more than an equal error elsewhere.

**Activation-aware Weight Quantization** (AWQ) uses observed activations to identify important weight channels. Rescaling protects their contribution when weights are rounded.

**GPTQ** converts groups of weights in sequence. It uses calibration inputs to estimate the effect of rounding on a layer’s output and adjusts remaining weights to compensate.

**SmoothQuant** rescales activations and the corresponding weights in opposite directions. The changes preserve the operation before rounding and reduce the range required for activations while increasing it for some weights. This can help when both use low precision.

#### Quiz

A converter reports “activation-aware” and produces a weight-only model. Is that inconsistent?

**Answer.** No. A method can observe activations to decide how to round weights while continuing to use higher-precision activations during serving. What informs the conversion and what gets stored are separate decisions.

#### Tips

Compare with simple rounding at the same bit width and group size. This isolates the benefit of the method from the benefit of finer scales.

### Quantization-aware training and mixed precision

**Quantization-aware training** (QAT) lets the model adapt to rounding errors. During forward passes, the training system simulates the effects of the intended rounding, often while retaining higher-precision trainable weights. The updates can compensate for the errors the model will encounter. The resulting model still needs conversion into the actual inference format. Because QAT requires training data and extra computation, first check whether post-training quantization meets the goal.

![When rounding enters the quantization process](reference/diagrams/lesson-21.svg)

Mixed-precision methods can preserve important features by computing their contributions at higher precision. LLM.int8() isolates the feature dimensions containing unusually large activation values. It computes their contribution in 16-bit precision, computes the remaining contribution with an 8-bit matrix multiplication, and combines the results. A mixed-precision conversion can also leave a sensitive layer, such as the one producing final scores, at its original precision. Test the errors that drove the choice.

Consider stations with rare three-letter codes. A converted model does well on general text but confuses two codes frequently. Try representative calibration material and inspect those errors separately. Test whether keeping a sensitive layer at higher precision or using QAT improves accuracy enough to justify the cost. A method name alone cannot explain the failure. Keep the original checkpoint, input and scoring rule fixed while comparing.

#### Quiz

A few rare station codes fail after conversion. How could you test whether a full training run is necessary?

**Answer.** Recheck calibration coverage, then restore suspected layers to higher precision one at a time. If a small exception recovers the codes within the memory budget, further training may add little.

#### Tips

Keep the original evaluation cases fixed while diagnosing. Confirm the chosen change on fresh examples before reporting a gain.

### Pruning and sparse execution

**Pruning** removes selected weights, often by setting them to zero. **Sparsity** measures the fraction of entries that are zero. SparseGPT chooses weights to remove from a trained model and adjusts surviving weights to limit the error on calibration inputs. Rounding a value to a shorter code and removing its contribution are different operations.

A dense kernel may still multiply by every zero. Storage and speed benefits depend on the supported sparse layout and kernel.

#### Quiz

A pruning pass sets half the weights to zero, yet latency barely changes. What should you inspect?

**Answer.** Check whether the runtime still loads dense tensors and executes dense operations. Sparse acceleration requires a supported pattern, representation and kernel.

#### Tips

Report the fraction of zeros separately from actual bytes stored and operations skipped. Index metadata and irregular access can erase projected savings.

## 22. Low-precision formats and hardware support

### Objective

Match a **number format** to the device and verify the effect on memory, latency and quality.

### Integer and floating-point formats

**INT4** and **INT8** are integer formats commonly combined with a scale. In a floating-point format, the exponent bits help set the magnitude, and the fraction bits (often informally called the mantissa bits) refine a value within that range. The span from the smallest to the largest usable magnitude is its dynamic range. At a fixed scale, the gaps between adjacent floating-point values generally widen as their magnitude increases.

Two eight-bit floating-point (FP8) variants illustrate the tradeoff between range and precision. Each uses one sign bit. E4M3 uses four exponent bits and three fraction bits. E5M2 uses five exponent bits and two fraction bits. Where both formats represent normal values, E4M3 distinguishes more nearby numbers. Very close to zero, that advantage can disappear. E5M2 covers a wider range, including smaller magnitudes near zero. Six-bit and four-bit floating-point formats make still tighter compromises. Support depends on the device and its software.

A **ternary** weight can be represented by one of three codes, such as −1, 0 and +1, with a shared scale. BitNet b1.58 trains with ternary weights. The number 1.58 is the approximate number of bits of information in a choice among three equally likely values. Packed files still need storage for codes and scales, and the runtime needs suitable operations. Simply rounding an arbitrary model to three values does not give it the behavior of one trained that way.

#### Quiz

A tensor has occasional very large magnitudes. Between E4M3 and E5M2 at the same scale, which would you try to reduce overflow?

**Answer.** E5M2 covers larger magnitudes. Its shorter fraction field can increase rounding error for common values, so test those too.

#### Tips

Inspect the actual compute and accumulation formats. A file’s storage precision does not specify the arithmetic inside the kernel.

### Block scaling and four-bit codebooks

**Block scaling** lets a group share a scale. Microscaling formats such as MXFP8 and MXFP4 store a scale alongside each small group.

For example, MXFP4 uses groups of 32 values with a power-of-two scale. NVIDIA’s NVFP4 uses groups of 16 values with an FP8 local scale and an additional scale for the tensor. The smaller groups and finer scale choices can represent local variation better at the cost of scale metadata. The formats have different layouts and require appropriate kernels.

Four-bit NormalFloat (NF4) uses a codebook of 16 levels designed for approximately normally distributed weights. A four-bit code selects a level, and the group scale restores its magnitude.

#### Quiz

Can a kernel built for MXFP4 read NVFP4 blocks unchanged just because both store four-bit values?

**Answer.** No. Two 16-value NVFP4 blocks can have different scales. One 32-value MXFP4 block must share a power-of-two scale. Use an NVFP4 kernel or requantize for MXFP4 and recheck accuracy.

#### Tips

Include scales, alignment and packing when estimating storage. A nominal four-bit tensor can take more than half a byte per value.

### QLoRA and adapter training

**Quantized low-rank adaptation** (QLoRA) combines a quantized, frozen base model with trainable low-rank adapters. During adapter training, the system can read the base weights in a compact format and perform arithmetic at higher precision. It saves base-weight memory while allowing the adapter to learn. It does not mean the entire training run, including gradients and optimizer state, uses four bits.

#### Quiz

The base model’s weights are frozen and stored in four bits each. Why can adapter training still run out of memory on long examples?

**Answer.** Activations grow with sequence length, and trainable adapters still need gradients and optimizer state. The base model’s storage is only one part of the budget.

#### Tips

Measure the first optimizer update and a later complete step with the longest expected batch. Optimizer state and update buffers can set the peak.

### Kernel support and measured speed

Kernel support determines whether a compact representation saves execution time. On a laptop, a compact model might be the only candidate that fits. On a server, the same file might require unpacking or conversion on every step.

Measure memory use at load time and during long requests. Compare time to first token, generation speed and task quality against a higher-precision baseline. Match the prompt mix and concurrency. The smallest download and the fastest acceptable service can be different choices.

![From a precision label to a defensible choice](reference/diagrams/lesson-22.svg)

#### Quiz

Two proposed models both store four-bit weights. One fits in memory yet decodes more slowly than a larger baseline. What evidence would explain that?

**Answer.** Identify the exact format, scales and kernel selected on that device. Look for unpacking or fallback work and measure timing at the same load. Compare accuracy too, since a quick but incorrect answer misses the goal.

#### Tips

Check both prefill and decode. Compact weights can reduce bytes read during decode but slow prefill if conversions are expensive.

## 23. Inference runtimes, kernels and serving engines

### Objective

Trace a **checkpoint** through the **inference engine** to the kernels that run a request.

### Checkpoint formats and architecture configuration

To generate text from a checkpoint, the runtime needs the weights, the model architecture and its configuration, a matching tokenizer and implementations of the required operations.

**Safetensors** stores named arrays of numbers. **GGUF** is a model file format that can carry weights, model metadata and several quantized layouts. **Open Neural Network Exchange** (ONNX) represents a graph of operations and can include or reference tensors. These formats carry different information. A file extension alone cannot tell you which operations or number formats your device can execute efficiently.

A model configuration specifies how to interpret the tensors, including layer count, hidden width and attention layout. Two variants stored in the same format can require different operations or tokenizers.

Draw one ordinary transformer forward step as a directed acyclic graph (DAG). Each node is an operation. Each arrow carries a result needed by a later operation. The generation loop can execute that graph again with a new token and updated cache. More general model formats can also express control flow, such as an ONNX Loop operator with its own body graph.

#### Quiz

A loader can enumerate every tensor in the file but cannot construct the model. Does that show the weights are corrupt?

**Answer.** No. Check the architecture identifier, configuration, tensor names and shapes, and runtime support for that variant. Reading arrays and implementing their computation are separate capabilities.

#### Tips

Version the weights, configuration, tokenizer and chat template together. A mismatch can produce plausible but incorrect output without a load error.

### Frameworks and device kernels

A **framework** such as PyTorch expresses a model as operations on tensors. A **kernel** executes the work on a device. JAX and TensorFlow also let developers express computations on arrays. The same matrix multiplication can run through different kernels depending on the device, shape and data type.

Hugging Face Transformers supplies architectures, tokenizers and generation utilities. Diffusers assembles components for iterative media generation. On NVIDIA GPUs, these libraries can use CUDA, the GPU programming platform. The CUDA **driver** talks to the hardware, while the runtime library helps applications allocate device memory and launch work.

On NVIDIA hardware, cuBLAS provides linear algebra routines such as matrix multiplication, and cuDNN supplies optimized neural-network operations. A kernel author can use CUTLASS templates and CuTe layouts to arrange tiles across threads and memory. FlashInfer supplies kernels for inference operations such as attention. DeepGEMM specializes in particular matrix shapes and number formats.

A runtime selects a compatible implementation. For example, XQA is an attention kernel optimized for decoding in supported models whose query heads share keys and values. It implements an attention design the model already has. A kernel that excels with many prompt rows may waste most of a tile on one decode row.

#### Quiz

A kernel works well on a long prompt but performs poorly on one decode token. What changed?

**Answer.** The matrix shapes and opportunities to reuse weights changed. Check which kernel ran for each shape and whether its tiles were mostly empty during decode.

#### Tips

Check the selected kernel in a profile. Installing an optimized library does not guarantee that the runtime used it for this shape.

### Fusion, graph replay and compilation

**Kernel fusion** combines compatible operations so an intermediate result can be used immediately. Imagine applying a bias and then an activation. Separate kernels may write the intermediate values to device memory and read them back. A fused operation can avoid that round trip.

**Graph capture**, as in CUDA Graphs, records a supported sequence of GPU operations and lets the runtime replay it with less launch overhead. Shape changes may require new captures or a fallback path. Fusion changes how work is grouped. Replay reduces the repeated cost of submitting work.

A **compiler** can turn a graph of operations into a plan specialized for a device and a range of input shapes. For example, PyTorch’s `torch.compile` can capture and optimize parts of a model. ONNX Runtime can hand supported parts of an ONNX graph to TensorRT and use another execution provider for the rest.

TensorRT can select implementations for an optimization profile that describes minimum and maximum supported shapes and a particular shape to optimize for. Retest a plan tuned for short sequences before using it with long ones. Check the supported GPU, software version and any explicit compatibility mode before moving a serialized plan. Rebuilding may be necessary.

#### Quiz

An engine replays a recorded GPU launch sequence for each token. Has it memorized the reply to that prompt?

**Answer.** No. Replay resubmits the captured GPU operations and their dependencies. The kernels still process the current inputs and weights and produce new values. A reply cache would store a result with a different reuse condition.

#### Tips

Measure compilation and graph capture separately from execution after warmup. A workload with many unseen shapes can pay setup costs repeatedly.

### Serving engines and request execution

A **serving engine** coordinates model execution, schedules token steps and manages cached state. A server accepts requests and returns results. Packages such as vLLM and SGLang can serve both roles.

For a service with long, repeated prompts, check how each engine reuses prefixes. vLLM can reuse KV blocks from a matching prefix. SGLang’s RadixAttention indexes sequences in a tree that branches where token sequences diverge. Test both repeated and unrelated prompts to see how much time the reuse actually saves.

![How a checkpoint becomes work on a device](reference/diagrams/lesson-23.svg)

For example, in a compatible deployment, NVIDIA Triton Inference Server can route an incoming request to its TensorRT-LLM backend. That integration connects the server to the language-model runtime. The runtime schedules sequences, manages KV blocks and selects kernels. The server returns the generated output.

Two different components use the word *backend*. The Triton backend is the integration above. TensorRT-LLM also uses *backend* for the software that executes the model. The version covered by NVIDIA’s migration guide uses PyTorch for execution and has removed the older TensorRT engine backend. Check the deployed release before assuming a compiled engine file is required. TensorRT itself still supports compiled plans for other applications.

#### Quiz

An engine supports a model family. What evidence would you require before selecting it for a quantized variant with long prompts?

**Answer.** Verify the exact architecture, weight layout, cache precision, device kernels and context limits. Replay the intended lengths and arrivals, checking output quality, memory and latency.

#### Tips

Keep a trace from one representative request. It can distinguish a queueing delay in the server from a slow kernel in the runtime.

### Local and browser runtimes

On a laptop, llama.cpp can run supported GGUF models on a CPU or a compatible accelerator. Ollama provides tools for running models locally. WebLLM can run supported models inside a browser through WebGPU, and Core ML can run compatible models on Apple devices. If two deployments use the same weights but differ in speed, trace the tokenizer, runtime, backend, kernel choices and transfers before changing the model.

On an edge device, the runtime must also fit the tokenizer, model, cache and temporary buffers within local memory and energy limits. If a converted model fails on one device, inspect its supported operations and formats before interpreting the failure as a problem with the learned weights.

#### Quiz

A model runs on a desktop but fails halfway through a long phone conversation. What should you measure before reducing the model size?

**Answer.** Measure the growing KV cache, peak workspace and available shared memory. Check for a device-specific operator fallback as input length increases.

#### Tips

Test sustained use with the intended power settings and verify whether any stage calls a remote service before claiming offline operation.

## 24. Batch scheduling and admission control

### Objective

Use **continuous batching** and **chunked prefill** to protect active streams under load.

### Concurrency and batch membership

**Concurrency** counts requests in progress. A **batch** is the particular set of work the engine processes together in one operation or iteration. Some concurrent requests may be waiting in a queue. Loading more requests into the queue does not guarantee the device can handle a larger batch.

A simple static batch starts several requests together and leaves their slots occupied until the group finishes. A two-token answer can leave an idle slot beside a long answer.

**Continuous batching**, also called **in-flight batching**, revisits membership at iteration boundaries. A finished request leaves the batch, and a waiting one can enter while others keep generating. The scheduler must budget both the number of tokens it can process in an iteration and the memory needed for each active request’s growing cache.

For a service that returns one result per input, such as an embedding encoder, **dynamic batching** can hold a new input briefly to gather others for a single forward pass. That adds a small wait to share the work.

In generation, the engine has an extra decision after *every* iteration. Suppose A finishes while B still needs ten tokens and C is waiting. C can take A’s place while B continues. Keep batch size, admitted sequences, queued requests and occupied KV blocks as separate measurements.

![How a waiting request joins a running batch](reference/diagrams/lesson-24.svg)

#### Quiz

A service has eight outstanding requests. Three are queued, and the other five each contribute one sequence to this iteration. What are the request concurrency and the batch size in sequences?

**Answer.** Concurrency is eight outstanding requests. This iteration runs five sequences. The three waiting requests add to concurrency without contributing work to this batch.

#### Tips

Record tokens per iteration as well as sequences. One long prompt can cost more than many single-token decode steps.

### Chunked prefill and stream interruptions

**Chunked prefill** divides a long prompt into smaller pieces so the scheduler can interleave them with active decode steps. Later chunks still need state from earlier chunks, and the model still processes the whole prompt. Smaller chunks can protect streaming pace but may delay completion of the long prefill or reduce device efficiency.

#### Quiz

Under load, already-streaming replies pause every time a large document arrives. Which scheduling change would you test first, and what cost would you watch?

**Answer.** Try processing the long prefill in chunks while reserving part of each iteration for ongoing generation. Compare gaps in existing streams and time to first token for the long document under the same arrivals.

#### Tips

Replay bursts of long prompts. A single document arriving at an idle worker will miss the interference you are trying to measure.

### Admission control and preemption

**Admission control** decides whether a new request enters execution, waits in a queue or is rejected. **Preemption** acts on a request that is already running. For example, if the worker runs out of KV blocks, an engine can suspend a sequence and release its blocks. If the engine discards the cached state, it must recompute it before generation can resume.

Length limits and bounded queues can protect existing sessions. To evaluate a policy, measure both the first-token delay for a new long prompt and the gaps between tokens in replies already streaming.

#### Quiz

A service repeatedly discards KV blocks for active users and then recomputes them. Would allowing a longer queue fix that waste?

**Answer.** No. The pressure comes from admitted work. Limit concurrent cache demand, reserve growth space and compare recomputation with the cost of waiting or offloading.

#### Tips

Track preemptions and recomputed tokens per completed request. High device activity can reflect repeated work.

## 25. Replicas, model placement and disaggregated serving

### Objective

Decide when to use **replication**, **model parallelism** or separate prefill and decode workers.

### Replicas and request routing

A **replica** is a serving copy of a model. A router can first filter workers by model version, adapter, region and health. **Load balancing** distributes requests among them. A lightly loaded worker may finish first, though a busier one with a long cached prefix can sometimes save more time.

During rush hour, extra replicas can reduce queueing by handling independent requests. A new replica needs resources and may start with an empty cache. Adding it does little for a single request that already has a worker to itself.

#### Quiz

One request is slow on an otherwise idle worker. Would adding another identical replica necessarily make it faster?

**Answer.** No. Replicas increase capacity for independent requests. With no queue, inspect single-request computation, transfers and client wait first.

#### Tips

Include cache warmth when comparing replicas. A newly added worker may initially repeat expensive prompt work.

### Parallelism across GPUs and nodes

With **model parallelism**, several devices cooperate on one request. Tensor parallelism exchanges partial results inside layers. Pipeline parallelism passes intermediate activations between groups of layers. Expert parallelism routes tokens to selected experts. These transfers also occur during inference. Splitting one small request across slow links can add more waiting than it removes. A **replica** can itself be a group of cooperating GPUs.

Inside a server, GPUs may communicate over PCIe or a dedicated link such as NVIDIA NVLink. Across servers, the fabric might use Ethernet or InfiniBand. The actual topology, link bandwidth, message size and synchronization points matter. A local cache read, a transfer to another GPU and a transfer across a network have different costs. Choose a split after identifying which data crosses which links and how often.

Suppose a model needs two four-GPU servers. Tensor parallelism (TP) across the four GPUs connected by fast links within each server splits the same layer’s matrix work. It can reduce one step’s compute time but requires frequent exchanges.

Pipeline parallelism (PP) across the servers puts earlier layers on the first server and later layers on the second. Intermediate activations cross that boundary as the request advances. Multiple requests can fill the stages. One short request alone leaves stages idle. This combination keeps the frequent exchanges within the fast group. A different network can favor a different split.

During training, gradients also travel through the stages in reverse order. Inference skips backpropagation. In a pipeline generating text, the selected token ID still has to reach the first stage as input for the next forward step.

Expert parallelism (EP) offers another choice for a routed model. One batch can use several experts on different GPUs at once. Tokens headed for a popular expert can leave other workers idle, and dispatching very few tokens may cost more than their computation. Measure expert load and transfers alongside tokens completed.

#### Quiz

Two four-GPU hosts have fast links within a host and slower links between hosts. Where would you first test tensor parallelism?

**Answer.** Within each host, where frequent layer exchanges use the faster links. Test a pipeline between hosts, then measure stage imbalance and the delay for a single request.

#### Tips

Profile communication at the message sizes the model sends. A large bulk-transfer benchmark can hide the cost of frequent small exchanges.

### Separate prefill and decode pools

**Disaggregated serving** gives prefill and decode separate worker pools. After a prefill worker processes the prompt, the system transfers the KV cache to a decode worker or gives it access to the cached state. A system such as NVIDIA Dynamo can orchestrate routing and the handoff. This allows the pools to scale independently or use different hardware.

For example, NVIDIA described Rubin CPX as a design for compute-intensive context processing. A deployment decision still needs measurements of prefill, decode and the transfer between them on the available hardware.

In a quiet station with short prompts, doing both phases on one worker may avoid an expensive handoff. Under heavy document traffic, a prefill pool may protect decode workers from long interruptions. Check transfer time and the queue at *both* pools before deciding.

![Three ways to distribute serving work](reference/diagrams/lesson-25.svg)

NVIDIA Dynamo can connect a planner that adjusts worker capacity, a router that considers worker load and cache locality, and workers that execute model steps. A key-value block manager (KVBM) tracks where blocks live. The NVIDIA Inference Xfer Library (NIXL) can move them between workers.

Follow one block from producer to consumer. Adding prefill workers can shorten the prefill queue while increasing pressure on a saturated link or lengthening the decode queue. Scaling the two phases independently is useful only when the handoff and the new balance justify it.

A **static split** reserves a fixed number of workers for each phase. For example, a deployment labeled 2P4D can run two prefill engines and four decode engines. Count the GPUs used by each engine separately when estimating cost. A dynamic policy adjusts that split as input and output lengths change. Moving capacity can require draining active requests, warming new workers and transferring state. Short bursts may end before reassignment helps.

#### Quiz

A long delay appears between prompt processing on one server and the first decode step on another. Which new part of this layout deserves its own trace?

**Answer.** Trace the cache handoff and the decode queue separately. If the transfer or wait dominates, adding prefill capacity alone may increase pressure on the slow stage.

#### Tips

Compare combined and split execution at the same total device count. Include both queues and the cost of moving or restoring state.

## 26. Inference latency, throughput and workload testing

### Objective

Use **request traces** and **goodput** to compare serving configurations under realistic traffic.

### Time to first token and streaming latency

From the client’s perspective, **time to first token** (TTFT) measures the wait from sending a request to receiving the first output token. **Inter-token latency** (ITL) measures the gaps between successive tokens. **End-to-end latency** runs through the chosen completion event, which may arrive after the final token.

A client sends a request at 0 milliseconds (ms) and receives three tokens at 800, 850 and 900 ms, respectively. TTFT is 800 ms. The two 50 ms gaps give a streaming pace of 20 tokens per second (TPS). Counting all three tokens over the full 0.9 seconds gives about 3.3 TPS. This second rate includes the initial wait and better describes the pace the passenger experienced across the whole reply.

![Measuring time to first token and inter-token gaps](reference/diagrams/lesson-26.svg)

The initial wait can include network transit, queueing, tokenization, prefill, first-token selection and buffering. Compare the client’s wait with the server’s elapsed time for the same request. The difference can reveal delays outside the server without relying on synchronized clocks. A client’s **time to first byte** (TTFB) can end at the response headers. TTFT ends at the first output token.

If one network chunk holds four tokens, its arrival does not reveal the three internal gaps. Specify whether the tool averages across tokens, chunks or requests. For a one-token response, there is no inter-token gap to measure.

#### Quiz

A dashboard reports 20 TPS after the first token, but the first useful token still takes 800 ms. Which part of the trace merits investigation?

**Answer.** Inspect the initial wait. Break out transport, queue, tokenization, prompt processing, any internal generation and buffering. The 20 TPS figure describes only the later gaps.

#### Tips

Record first visible content separately from first byte and first generated token. Include retrieval, tool calls and rendering when measuring the full application.

### Throughput, goodput and tail latency

**Throughput** reports work completed per unit of time, such as output tokens per second across the whole service. One busy server can produce many tokens per second while individual users wait in a queue. **Goodput** counts work that meets the stated success criteria per unit of time. For example, count responses that are correct and arrive within the latency target, then divide by the number of seconds in the measurement period. Before comparing runs, specify a service-level objective (SLO), such as receiving the first token within one second for 95% of requests. State which requests and time interval count.

A **percentile** locates a value within a distribution. The median, or p50, marks the middle. If the 95th percentile (p95) of latency is two seconds, about 95% of requests finish within two seconds. The 99th percentile (p99) highlights delays near the upper end of the distribution. Small samples make extreme percentiles unstable.

#### Quiz

Over ten seconds, a service completes 100 requests. Twelve fail quality checks. Eight others miss the deadline. What is the service’s goodput?

**Answer.** With both conditions required, 80 responses qualify. Goodput is eight acceptable responses per second even though throughput is ten completions per second.

#### Tips

Count timeouts and cancellations in the submitted population. Dropping them from the report can make an overloaded service appear faster.

### Input and output length distributions

**Input sequence length** (ISL) counts formatted prompt tokens, including role markers. **Output sequence length** (OSL) counts the tokens actually generated under a stated counting convention. An output limit is a ceiling. A reply with a 500-token limit may end after 12 tokens. Keep the two observed lengths paired *per request*. A published context window tells you what might fit under supported settings. It tells you nothing about how often passengers use it.

Read the heat map as counts in four bins. Columns group requests by input length, and rows group them by output length. Darker cells contain more requests. In this example, short inputs have about 500 tokens and long ones about 20,000. Short outputs have about 100 tokens and long ones about 4,000. Each counted request appears in exactly one cell.

![Input and output lengths for 100 station requests](reference/diagrams/workload-shapes.svg)

- **Short input, short output — 60 requests.** A platform lookup does little model work. Queueing, network transit or kernel launch overhead can dominate the wait for the first token.
- **Long input, short output — 25 requests.** Summarizing a long timetable in one sentence requires substantial prefill work and a large initial cache, followed by a brief decode. Compare prefill time and cache occupancy for these requests.
- **Short input, long output — 10 requests.** Drafting a route guide from a short instruction keeps a decode slot busy. As decode processes each new position, its keys and values enter the ordinary full-attention cache. Watch inter-token gaps and how long blocks stay occupied.
- **Long input, long output — 5 requests.** Rewriting a long timetable combines an expensive prefill with a long-lived, growing cache. A few such requests can occupy much of a worker’s cache while dozens of short ones finish.

Knowing that 30 inputs were long and 15 outputs were long would not tell you that five requests were long on *both* axes. Keep a joint length distribution and capture arrival times, including bursts and jitter (variation in spacing).

Compare estimated demand with actual cache blocks, active sequences, token batch size, memory high-water mark, TTFT, inter-token gaps and aggregate output tokens per second. A GPU utilization reading of 90% alone cannot distinguish a full cache from a slow transfer or a saturated compute unit.

#### Quiz

During the next shift, long-input, short-output jobs replace 20 of the short lookups. The median TTFT improves, yet p95 rises and more passengers cancel. Which measurements would help you decide whether to change prefill scheduling?

**Answer.** The long-input, short-output cell now holds 45 requests. Compare arrivals, queue time, prefill time and cache blocks within each length bin. Track token gaps for streams already running. Include cancellations in the outcome counts. Try a different prompt chunk budget against the same arrivals and keep it only if more passengers get acceptable answers within their targets.

#### Tips

Keep paired lengths and arrival timestamps in the replay. Sampling the two lengths independently can create input–output pairs that never occurred or distort how often they occurred.

### Load testing and configuration selection

A trace follows the stages of one request. A load test supplies many requests under a defined arrival pattern. Keep the arrival pattern, streaming policy, initial cache state, hardware and model revision fixed unless you are testing one of those factors. Separate cold starts from warmed runs and repeat trials. An average over short prompts tells you little about the wait for long documents.

Suppose daytime lookups favor short queues, while overnight document jobs can fill large batches. One option is a conservative common configuration. Another is a pair tuned separately for daytime requests and overnight jobs. One might reserve small iteration budgets for the live queue and allow larger prompt chunks overnight.

Route by the job’s declared needs and observed input length. The final OSL is unknown at admission, so use measured distributions, explicit output caps and a route for unexpected lengths. Splitting traffic can strand capacity or cool a useful prefix cache.

A **closed-loop test** can maintain fixed concurrency by starting new requests as others finish. An **open-loop test** follows an independent arrival schedule, even when the queue grows. Include a burst at shift change.

For a capacity comparison, replay the same input and output lengths and arrival times. For quality and goodput, replay the actual prompts with the same generation settings and allow normal stopping. Forcing a fixed length can cut an answer short or extend it past its natural end. Record actual lengths, quality, tail TTFT and ITL, acceptable completions and cost. Keep the common configuration if specialization merely moves the wait to another group.

A general Hypertext Transfer Protocol (HTTP) load generator measures request and response behavior. A model-aware tool such as NVIDIA AIPerf can also account for token lengths and streaming events. Confirm which boundaries the tool observes before interpreting its counters.

#### Quiz

A service passes a test with 100 concurrent clients but fails when commuters arrive at a fixed rate. What could the first test have hidden?

**Answer.** Closed-loop clients wait for completions before issuing more work. As latency rises, they send fewer requests per second. Replay the actual arrival rate independently of completions and watch queue growth and cancellations.

#### Tips

Report the offered rate and the completed rate together. If arrivals outpace completions, check the queue, active requests, rejections, errors and cancellations.

### Profiling an inference bottleneck

A benchmark tells you *whether* a workload met its target. A **profiler** locates work inside the run. PyTorch Profiler can connect a model operation to CPU and device activity. Nsight Systems shows when launches, transfers and kernels overlap or leave a gap. Nsight Compute examines a particular kernel’s throughput, memory traffic and occupancy. Confirm any speedup with the profiler disabled because profiling can change the timing.

#### Quiz

The GPU timeline shows gaps between short kernels. Which evidence would distinguish slow host submission from a bandwidth-bound kernel?

**Answer.** Correlate host calls and device launches on a timeline first. For time inside a busy kernel, inspect memory traffic and utilization. A gap between launches can have an entirely different cause.

#### Tips

Use a short representative profile to locate the delay. Repeat the full load test without instrumentation to estimate the actual benefit.

## 27. Production capacity, rollouts and reliability

### Objective

Plan **autoscaling**, failure recovery and a **canary rollout** against a measurable service target.

### Containers, placement and cold starts

A **container image** packages the model-serving program and its user-space dependencies. A Dockerfile is the recipe used to build an image. Starting a container runs that prepared image. Weights can be included or fetched separately from versioned storage. Pinning the base image, libraries and checkpoint makes a second replica easier to reproduce. A container still needs compatible host hardware, drivers and access to the weights.

An NVIDIA NIM inference microservice packages supported model-serving software and hardware-specific profiles. Pick a supported profile and test its output quality and latency on representative traffic.

A cold start can include waiting for a GPU node, pulling image layers, fetching weights, warming kernels and passing readiness checks. Preloading the image saves download time. A warm worker can also skip model initialization.

A Kubernetes Deployment specifies how many replicas should run. The scheduler places each Pod (one or more containers that run together) on a node with the requested resources. A job-admission queue may decide when a batch job gets GPU quota. Inside a running Pod, the inference engine decides which requests to process at each step.

#### Quiz

The serving image is already on the node. Why might the first request still wait a minute?

**Answer.** Placement, weight retrieval, initialization, compilation and readiness checks can remain. Trace each stage before deciding whether to preload more image layers.

#### Tips

Use a small, representative request to check readiness. A server can accept connections well before it can run inference.

### Autoscaling and warm capacity

**Autoscaling** changes capacity as demand changes. Scaling all the way to zero saves idle capacity, but the next arrival may wait for a **cold start**. A warm spare costs money during quiet periods. Queue age, arrival rate, active tokens and memory pressure can explain a rush-hour delay better than average processor utilization alone.

A worker joins the ready pool once it can serve a real request. A short **autoscaling window** notices bursts quickly but can add and remove replicas too often. A longer window smooths noise but can react too late. If traffic reliably surges when the 08:00 train arrives, start a replica before then.

Measure how many active requests each worker handles *within* the latency target, then account for headroom while new workers start. An embedding encoder, a language model and a speech synthesizer may each need a different replica count. If only the speech synthesizer has a queue, adding replicas of the other two stages wastes capacity.

Set a **minimum** for warm replicas and a **maximum** for cost or capacity limits. An averaging window smooths the demand signal. A stabilization window can retain recent capacity recommendations, while a cooldown can delay another change. These controls depend on the autoscaler. To scale from zero on demand, the system needs a trigger that works while all workers are offline, such as a queue monitored by the autoscaler. The system can queue that request or ask the client to retry.

#### Quiz

All workers are at capacity. Traffic doubles for 30 seconds, and a replica needs 90 seconds to start. Can reactive scaling alone keep the wait under two seconds?

**Answer.** No. For a predictable surge, start capacity early. Otherwise test a minimum number of warm replicas, queue limits or load shedding. Extra idle replicas increase cost and can leave batches underfilled.

#### Tips

Scale the stage where work accumulates. Compare the oldest request’s remaining time budget with the time it takes a new worker to become ready.

### Streaming protocols and asynchronous jobs

**Server-sent events** (SSE) can deliver text updates over a response stream. A **WebSocket** lets both ends send messages over an open connection. **gRPC** (a remote procedure call framework) can support one-way or two-way streams.

The person asking where to board needs an answer quickly. An overnight job that summarizes notices can prioritize total completions. A client cancellation should release work when the server can safely stop it. Retrying a partially streamed answer as though nothing was sent can duplicate text for the reader.

A software development kit (SDK) can wrap HTTP requests so client code can call a method and consume a stream. Reusing a connection avoids repeating setup work. If the service responds quickly but the app still feels slow, time how long the client spends parsing each event and updating the display. For an asynchronous overnight job, the service can return a job ID immediately, queue the work and let the client poll for the result. The service can also send a **webhook**, an HTTP callback that signals completion.

#### Quiz

An overnight job takes an hour and the client disconnects after a minute. Which interface lets the client obtain the result later?

**Answer.** Submit an asynchronous job and keep its identifier. The client can poll or receive a completion callback. A live stream alone offers no durable result lookup.

#### Tips

Choose a two-way stream for interactive audio that must accept interruptions. A one-way text stream can be enough for an ordinary generated reply.

### Timeouts, retries and duplicate work

A timeout sets a limit on waiting. Bounded retries with backoff spread repeat attempts over time.

An **idempotency key** identifies one logical submission. When creating a job, the service records the authenticated caller, key and request parameters in the same atomic operation. During the retention period, a matching retry returns the existing job ID. If the same caller reuses that key with different parameters, the service should reject the mismatch.

A partially delivered stream needs an explicit recovery rule. A retry can regenerate a different continuation, so appending it blindly can duplicate or contradict text already shown.

#### Quiz

A job was accepted but its acknowledgment was lost. Will a new idempotency key on retry prevent duplicate execution?

**Answer.** No. A new key can create a second job. Retry as the same caller with the original key and parameters while the service still retains the record.

#### Tips

Set a total deadline across attempts and include backoff. Independent long timeouts at several layers can exceed the passenger’s entire wait budget.

### Canaries, shadow traffic and rollback

A **canary** rollout directs a small share of traffic to a new revision so you can compare the two revisions under similar conditions. A **blue-green deployment** keeps two environments so traffic can switch between them. Keep model, tokenizer, template, precision, adapter and runtime revisions identifiable. A readiness check can send a synthetic prompt and verify a useful answer.

![Deciding whether to expand a canary rollout](reference/diagrams/lesson-27.svg)

With **shadow traffic**, the service sends a copy of each selected request to the candidate, but passengers receive only the established service’s reply. Measure the candidate’s timing and evaluate its output on the shadow path without repeating downstream actions. A mirroring proxy that discards candidate responses cannot perform that comparison on its own. Mirroring costs real capacity and needs the same data permissions as the original request.

A rolling deployment gradually replaces replicas. Budget for old and new workers to overlap, keep old streams draining, and admit traffic only to ready workers. Pin and roll back the complete working revision, including its tokenizer.

If one replica fails health checks, stop routing new requests to it. Drain in-flight work when safe, replace the faulty replica and verify recovery with a known request. Track the effect on the remaining workers’ queues.

#### Quiz

A new revision answers quickly but silently drops the final field in a passenger notice. What should control expansion of the canary?

**Answer.** Require both correct output and acceptable latency. If a required field is missing, halt the rollout and return traffic to the previous revision while you investigate.

#### Tips

Keep the incumbent available until the candidate passes its quality and latency checks. Include rollback time in the capacity plan.

### Regional failover and data boundaries

In an **active-active** deployment, both regions normally serve passengers. If one fails, the other needs enough spare capacity to absorb its traffic. In an **active-passive** deployment, a standby begins serving after failover. Its readiness, capacity and start time determine the wait.

A geographic router can first exclude regions where processing the data is prohibited and then favor a nearby healthy region with capacity. Residency constraints can apply separately to processing, stored prompts, caches, backups and logs. Data sovereignty includes the jurisdiction governing that data. An idle GPU in an ineligible region does not increase usable capacity.

**Identity and access management** (IAM) determines who can do what. A client that can submit a request need not have permission to download weights, reconfigure workers or read logs. Isolate each customer’s state. Apply access and retention controls to caches, backups and traces as well as the primary data. Collect timings and token counts without recording private prompts by default.

#### Quiz

A standby has enough GPUs and the correct model revision, but its logging destination is outside the permitted region. Can it take traffic?

**Answer.** Only after the entire processing and logging path meets the applicable requirements. Use an approved fallback or the defined degraded mode in the meantime.

#### Tips

Exercise failover under load. Include a cold cache and confirm the surviving regions have enough capacity to maintain the service target.

### Multi-cloud placement and procurement

A **control plane** decides placement and routing. A **workload plane** is where a cluster actually runs the model. A large-scale cloud provider (a hyperscaler) and a specialist GPU cloud (sometimes called a neocloud) may offer different inventory and network layouts.

On-demand capacity, reservations and interruptible workers suit different demand patterns. A pricing commitment may lower the rate without reserving GPUs in the zone you need. **Bin packing** means finding an eligible placement that leaves useful space for other jobs. Eight free GPUs scattered over separate slow links may be a poor substitute for eight in one connected group.

If a region fails, a fallback needs enough capacity and a compatible deployed revision in a permitted location. Interruptible workers, often sold as spot capacity, are better suited to retryable offline jobs than to long live streams. Weigh redundant capacity, data transfer, idle time and retries when comparing cost per acceptable completed answer. A cheap worker that repeatedly loses long jobs can increase that cost.

#### Quiz

You can obtain eight GPUs now, spread across several sites. Are they a substitute for one eight-GPU host?

**Answer.** Possibly for independent replicas that fit individually. A tensor-parallel model may need frequent, low-latency exchanges within a tightly connected group. Check placement, topology and allowed regions.

#### Tips

Match interruptible capacity to resumable work. Include repeated computation and transfers when pricing a long job.

### Service objectives, observability and cost

A service-level objective (SLO) sets a measurable target. A service-level agreement (SLA) is a commitment with defined terms. Observe errors, stage times, queue age, cache occupancy, saturation and task quality by revision and region. An alert tied to slow or missing passenger answers tells the operator where to start tracing.

Suppose that over one shift, compute, storage, network and idle capacity cost 120 currency units. If 600 answers meet the task and timing goals, that is 0.20 units per acceptable answer. Dividing by all attempts, including retries and failures, would understate the cost per acceptable answer.

#### Quiz

With the same 120-unit spend, retries increase total attempts but only 480 answers meet both targets. Has the cost per acceptable answer fallen?

**Answer.** No. Cost per acceptable answer rose from 0.20 to 0.25 units. Compare errors, queue age and latency by revision before purchasing additional capacity.

#### Tips

Correlate client, queue and worker timings with a request identifier. Use aggregate metrics for alerts and narrowly scoped traces for diagnosis.

## 28. Vision-language models and retrieval

### Objective

Trace how visual features and retrieved passages guide a **vision-language model** or a **text generator**.

### Visual encoding and frame sampling

A **vision-language model** (VLM) can answer a question about an image. In one common design, a vision encoder turns image patches into numerical features. A learned connector translates those features into representations the language model can use alongside its text input. Some architectures insert the features into the input sequence, while others let text positions attend to them through a separate mechanism.

At higher input resolutions, the encoder may process more patches and the language model may receive more visual tokens. Prompt word count alone can underestimate the cost.

Imagine asking “Which platform is on the yellow sign?” The language model needs visual evidence of the sign as well as the question. Reducing resolution can save work but make the tiny printed numeral illegible.

A video model may encode only selected frames. A brief platform change between those frames can go undetected. A multimodal model may also accept audio or generate another modality if its architecture and training support that capability.

#### Quiz

A sign appears for half a second while the system samples one frame every two seconds. What would you check before tuning the decoder?

**Answer.** Inspect the exact frames and resolution given to the vision encoder. The sign may be missing or illegible. Compare against a run with a readable frame.

#### Tips

Measure visual input size after preprocessing. Tiling a high-resolution image can create more model positions than the text prompt suggests.

### Cross-attention and multimodal conditioning

In **cross-attention**, queries come from one stream and read keys and values from another. For example, a decoder can use text positions to query visual features. In BLIP-2, a separate querying transformer (Q-Former) uses learned queries to read the vision encoder’s features. It passes a compact visual representation to the language model.

Visual instruction tuning trains on examples of questions or instructions about images and the desired replies. An **omni-modal** system can handle several input and output types, such as speech, images and text. Check which directions a particular model actually supports.

In SpecVLM, the draft model sees a compressed visual representation. The target model verifies proposed text tokens using its full visual context. If the drafter misses a small platform numeral, its proposals may be rejected more often, which costs time. SpecVLM’s verification rule preserves the target’s output distribution even though the drafter sees less detail. Whether the target itself reads the numeral correctly is a separate accuracy question.

#### Quiz

In a decoder that reads visual features through cross-attention, where do the query and the keys come from?

**Answer.** The query comes from the current text representation. Keys and values come from the encoded visual stream. A model with a separate querying component may instead use learned query vectors there.

#### Tips

Confirm which visual evidence reaches the target and which reaches a speculative drafter. Low acceptance and poor final accuracy require different investigations.

### Image ranking, segmentation and text recognition

**Contrastive Language–Image Pretraining** (CLIP) trains image and text encoders on paired examples so compatible images and descriptions receive similar representations. It can rank candidate captions without generating a sentence. Segment Anything takes an image and a prompt such as a point or box and produces a **segmentation mask**, marking the selected pixels. Locating the yellow sign, reading its lettering and explaining what it means are three distinct tasks.

**Optical character recognition** (OCR) converts visible lettering into text. A pipeline might first isolate a sign, then read the characters, then use timetable data to interpret the result.

#### Quiz

A model accurately outlines every sign but frequently reports the wrong platform. Which output would you evaluate next?

**Answer.** Inspect the cropped sign and score character recognition against the printed number. A correct mask tells you where the sign is. The system still needs to read the numeral.

#### Tips

Score exact characters for critical identifiers. A one-digit error can leave the general caption perfectly plausible.

### Retrieval embeddings and pooling

A **retrieval embedding** is a vector that represents a query or passage for comparison. **Pooling** combines position-level features into one representation, for example by averaging the features of nonpadding tokens. **Cosine similarity** measures how closely the vectors align in direction. The scoring rule and pooling scheme must suit the trained encoder.

An encoder such as BERT can use context on both sides of a word to represent it in a passage. Sentence-BERT lets you encode each sentence independently, store its vector and compare it with a query vector at retrieval time. Some retrieval systems use different prompts or encoders for the query and document sides.

A **vector database** indexes precomputed passage vectors. Embed the passenger’s question, find nearby vectors and retrieve the associated text. A stale index can return an old timetable even if the language model follows its instructions perfectly.

An encoder-only model can pool bidirectional features. A decoder trained for retrieval may use the last relevant position, which can see the preceding passage. Follow the pooling rule used in training. A generation checkpoint alone gives no guarantee of good retrieval embeddings.

#### Quiz

A team switches embedding models but keeps the document index because the new query vectors have the same dimensions. Why might retrieval fail?

**Answer.** Equal dimensions do not imply a common representation space. Re-encode the documents with the matching model unless the new query encoder was trained for the existing index.

#### Tips

Check query and document instructions separately. A missing retrieval prefix can change rankings even with the right checkpoint.

### Indexing and retrieval-augmented generation

**Retrieval-augmented generation** (RAG) gives a generator evidence retrieved for the current request. In a common design, the app adds selected passages to the prompt. For a question about bringing a bicycle on a train, the app ranks passages by how closely their embeddings match the query vector. It sends the top passages to the generator. Retrieval supplies evidence from indexed documents without updating the language model. Its freshness depends on which documents the index contains. A similar passage may concern the wrong station or date, so test retrieval relevance separately from the answer that follows.

![How visual features and passage vectors are used](reference/diagrams/lesson-28.svg)

For this single-vector index, each passage needs one encoder pass and a pooling step. There is no token-by-token answer or growing generation KV cache. Group passages of similar length to reduce padding and keep each batch within its token budget. A serving engine such as Hugging Face Text Embeddings Inference (TEI) can batch this work.

**Matryoshka representations** are trained so the first dimensions of a vector remain useful at several shorter lengths chosen during training. Storing fewer dimensions saves index space and comparison work. Test whether the shorter vectors still retrieve the correct platform notices. Arbitrarily truncating a different encoder’s vectors has no such training guarantee.

Batch document encoding for throughput. Give interactive queries a latency target and limit indexing batches or reserve capacity for queries. Otherwise a large indexing run can delay live requests.

#### Quiz

The generator quotes yesterday’s notice. How would you distinguish a stale index, a retrieval error and a generation error?

**Answer.** Look for today’s notice in the index. If it is present, check its rank and whether the app included it in the prompt. If the model received the correct notice, check how it used the date and the evidence.

#### Tips

Compare semantic retrieval with an exact lookup for structured keys such as train number and date. Similar wording alone cannot enforce a date filter.

## 29. Speech, image and video generation

### Objective

Identify bottlenecks and choose quality checks for **speech synthesis**, transcription and **diffusion**.

### Speech recognition and diarization

**Automatic speech recognition** (ASR) converts spoken audio into text. In an encoder-decoder design such as Whisper, the encoder reads a **log-mel spectrogram**, a grid showing energy in each frequency band over short time intervals. The mel scale approximates how people perceive differences in pitch. Taking the logarithm compresses the range of energy values. The decoder uses the encoded features to generate a transcript.

A long recording may need to be processed in chunks. Overlap adjacent chunks or supply the previous transcript as context to help recover words at a boundary. Overlap preserves audio that a cut might split. The transcript provides linguistic context. Check for repeated words when merging the transcripts.

Whisper can estimate start and end times for transcript segments. Its optional word-level alignment estimates when each word starts and ends. **Speaker diarization** estimates which speaker was active when. Producing an accurate transcript with anonymous speakers does not establish their real identities.

For a passenger speaking live, **voice activity detection** (VAD) estimates where speech starts and ends. Waiting longer before declaring silence can preserve the end of a sentence but delays the reply.

For an hour of recorded announcements, independent chunks can be batched on one GPU or distributed across workers, then merged in timestamp order. Split near pauses and check for clipped words or speaker changes at boundaries. Larger batches can raise file throughput while making a single live chunk wait. Evaluate recognition errors as well as elapsed time.

If a word disappears at a boundary, transcribe a short span with context from both neighboring chunks. Align timestamps and remove overlaps before replacing the original segment.

#### Quiz

Station names vanish at chunk boundaries even though most words are correct. Which diagnostic would you try first?

**Answer.** Compare the boundary audio with the transcript and run the same span with overlap. Check both missing and duplicated words before changing the recognition model.

#### Tips

Score speaker attribution separately from word accuracy. A perfect transcript can still assign the announcement to the wrong speaker.

### Streaming speech synthesis

**Text-to-speech** (TTS) converts written text into spoken audio. For example, a speech model can predict a spectrogram, a representation of sound energy across frequencies over time. A **vocoder** turns that representation into audio samples. A streaming system tries to make the first playable audio available promptly and keep later chunks arriving before playback runs out.

**Real-time factor** (RTF) is the processing time divided by the duration of the audio. Generating ten seconds of speech in five seconds gives an RTF of 0.5. On average, the system generates speech twice as fast as it plays. The listener can still experience a long initial silence if most of that work happens before the first audio chunk is returned.

A voice assistant can connect ASR, a text model and TTS in a cascade. A transcription error then becomes input to the next stage. Starting synthesis on a short phrase can shorten the wait for the first sound, while waiting for a complete sentence can make the intonation more natural.

A direct **speech-to-speech** model can use audio features or discrete sound tokens to carry timing and tone that a transcript might drop. A **neural audio codec** learns to encode sound into compact codes and decode those codes into a waveform. The Multi-Scale Neural Audio Codec (SNAC), for example, uses codes at several time resolutions. Evaluate time to first playable sound and gaps during playback separately.

#### Quiz

A voice assistant reports high text throughput and an RTF of 0.5, yet passengers hear long pauses. What would you measure?

**Answer.** Measure the time to the first usable text phrase, the time to the first playable audio and any subsequent gaps in playback. Trace recognition, text generation, synthesis and client buffering separately.

#### Tips

Check chunk arrival against the playback deadline. Average synthesis speed can hide a single chunk that arrives too late.

### Latent diffusion and the denoising loop

**Latent diffusion** generates an image by refining a compact numerical representation of it, called a **latent**. A text encoder represents the prompt separately. In a typical text-to-image diffusion pipeline, the image latent begins as random noise.

Consider a Stable Diffusion model trained to predict noise. At each step, the denoiser uses the current latent, the timestep and the encoded text to estimate the noise component. The scheduler uses that estimate to update the latent for the next step. Some models predict a different quantity, such as velocity, and require a matching scheduler configuration.

A variational autoencoder (VAE) learns to encode an image in a smaller latent space and decode it back to pixels. The generator uses the decoder to turn its final latent into the picture. Each denoising step revises the current image representation across many spatial positions.

![How text, speech and images are generated](reference/diagrams/lesson-29.svg)

The figure shows what changes at each step in three generation pipelines. A language model extends a token sequence, a vocoder produces audio samples, and a diffusion scheduler revises the existing latent before the image decoder produces pixels.

#### Quiz

The denoiser predicts noise correctly for a given timestep, but the next latent looks wrong. Which component should you inspect?

**Answer.** Check the scheduler, timestep order and prediction type. The scheduler applies the update and must interpret the prediction in the form used during training.

#### Tips

Hold the initial noise and conditioning fixed when changing schedulers. Otherwise variation between samples can obscure a broken update.

### Image conditioning and guidance

A **U-Net** denoiser extracts progressively coarser features and then restores spatial detail. Skip connections carry features between stages with matching resolutions. A diffusion transformer (DiT) treats latent patches as a sequence and applies transformer blocks to them.

In the optional Stable Diffusion XL (SDXL) base-and-refiner pipeline, the base handles the early denoising steps. The refiner takes the partially denoised latent through the final lower-noise steps before the VAE decodes it.

A CLIP text encoder can supply the text representation used for conditioning. ControlNet adds a learned conditioning path for inputs such as edges or a pose. A node-based tool such as ComfyUI can expose the encoder, noise source, denoiser, scheduler and decoder as connected steps. Changing a connection or the input condition changes what the generator is asked to draw.

An image prompt adapter (IP-Adapter) can use features from a reference image to steer appearance. Its strength controls how much those features guide the result.

**Classifier-free guidance** uses two predictions for the same noisy latent, one with the prompt and one with an empty or negative prompt. The difference estimates how the prompt changes the prediction. A common implementation evaluates both conditions in one batched denoiser forward pass. That pass can launch many GPU kernels and does more arithmetic than a single-condition pass.

A pipeline may disable guidance late, once composition is established, to avoid the extra prediction. Use the same starting noise for the prompt “a blue ticket on a red bench.” Check the colors, the ticket’s position and the fine detail. There is no cutoff that works for every model and prompt.

Increasing the guidance scale gives that difference more weight in the update. A negative prompt can discourage unwanted features without guaranteeing their absence.

#### Quiz

Both guidance branches run in one batched forward pass. Can disabling one reduce GPU work even if the number of forward passes stays the same?

**Answer.** Yes. Each pass processes a smaller batch and can require fewer arithmetic operations. Measure step latency and compare prompt fidelity.

#### Tips

Test spatial constraints, colors and small text individually. A visually appealing result can ignore a requested relationship.

### Fewer denoising steps and approximate reuse

You can speed up image generation by training a model to take fewer steps or by reusing intermediate results across steps. Both approaches help most when denoising dominates latency.

An image denoiser reuses weights across patches. Its matrix operations may be compute-bound even for one image. Time the denoiser, text encoder and final image decoder separately before choosing an optimization.

A **latent consistency model** is trained to reach a consistent clean prediction from different points along the denoising path, allowing a few large steps.

In a generative adversarial network (GAN), a generator learns to make samples while a discriminator learns to tell them from real ones. Generating a new sample usually needs only the generator. Adversarial diffusion distillation combines a teacher’s guidance with a discriminator’s feedback to train a fast diffusion student.

**TeaCache** estimates how much a diffusion transformer’s output would change by comparing inputs adjusted for the current and previous timesteps. When the accumulated estimate stays below a threshold, it can reuse a previous residual, the correction computed by a stack of transformer blocks. The image latent has changed, so the reused result is only an approximation.

#### Quiz

An optimization skips several denoiser evaluations. What evidence distinguishes a speedup from a change that simply sacrifices detail?

**Answer.** Compare end-to-end time and denoiser time on the same prompts and starting noise. Review detail, prompt adherence and failure rates against the full-step baseline.

#### Tips

Record which layers or steps actually ran. Reusing a block’s output and eliminating a whole timestep save different amounts of work.

### Video attention and context parallelism

In a video diffusion model with separate spatial and temporal attention, **spatial attention** connects patches within a frame and **temporal attention** connects observations across frames. These connections help keep appearance and motion consistent. A train door that changes color halfway through a clip is a failure a still-image check could miss.

A cascade can generate coarse frames, then refine spatial resolution or add intermediate frames. At the same duration, a higher frame rate means more pictures to model. More frames or finer patches can sharply increase memory use and the number of pairwise interactions at each step.

Distillation can train a video model to need fewer steps. Simply lowering the step count on an arbitrary model may degrade motion or detail.

Optimized attention tiling saves memory traffic. A low-precision attention kernel such as SageAttention changes the arithmetic as well. Profile the actual steps and compare visual quality, including motion.

When a clip’s latent positions exceed one device’s budget, **context parallelism** distributes them across devices. Ring attention circulates key and value blocks so positions can still draw on remote frames. For a speedup, the time saved on each device must exceed the time spent waiting for those transfers.

In a causal text decoder with fixed weights and position settings, appending tokens leaves earlier states unchanged. Each video denoising step can change the latent for an existing frame. Treating its old keys and values as an exact cache for the next step would use stale information.

#### Quiz

Can a video model reuse a frame’s keys and values from the previous denoising step without changing the result?

**Answer.** Usually no. The frame’s latent has changed, so reusing its earlier keys and values is an approximation. Check motion, appearance and temporal consistency over the entire clip.

#### Tips

Compare clips at the same resolution, frame count and duration. Check continuity at chunk boundaries as well as sharpness within frames.

## 30. Diagnosing latency and quality regressions

### Objective

Use a **controlled comparison** to isolate a serving regression and decide whether to keep the change.

### Locating a first-token delay

A **request trace** separates a late start from slow generation. Formatted text becomes token IDs and embeddings. Prefill saves keys and values while the last prompt position supplies scores for the first token. Decode extends the sequence, and the server streams the resulting text. The same fixed weights serve the whole request.

Two stations use the same model revision. At one, passengers type short questions. At the other, software attaches a long block of common rules before each question. Client traces show a longer time to first output token at the second station after the morning rush begins. Later token gaps are similar at both stations.

Start at the input. Compare the actual formatted tokens, including the start of each prompt and its length. At the service boundary, separate queue time from prefill time.

In this example, the queue stays short and workers reuse few cached prompt tokens. They repeatedly process the same long rules. Tracing the formatted tokens reveals that a unique ticket number precedes the rules. The rules are identical, but each ticket number gives them a different preceding context. An exact prefix cache cannot reuse the rules across those requests.

#### Quiz

What points to a missed prefix-cache opportunity rather than general overload?

**Answer.** The queue stays short while workers repeatedly process a long shared passage. The formatted tokens show a specific early mismatch. Similar later gaps also point away from slower decode.

#### Tips

Compare the first differing token and its position within a cache block. The same visible text can have a different token prefix.

### Testing a prompt-order change

A **controlled comparison** isolates the effect of one change. Move the shared rules before the ticket number while preserving the message roles, permissions and meaning of the instructions.

![Testing whether prompt order prevents prefix reuse](reference/diagrams/lesson-30.svg)

First compare both orders with prefix reuse disabled. Starting with an empty cache is insufficient because the first request can populate it for the next one. Keep the model, generation settings and arrival schedule fixed. Check token counts because reordering can change tokenization.

Then enable reuse. Give each prompt order its own empty cache. Prime both with the same station rules and a separate set of tickets that never appear in the test. Replay the same held-out requests for both orders. Compare matched prefix tokens, prefill time, queue time and the 95th percentile of time to first token (TTFT). Look for an extra benefit from putting the rules first when reuse is enabled.

Check whether the model still follows the rules and uses the correct ticket. A lower total wait with no increase in shared-prefix reuse would weaken the proposed explanation. Faster wrong-platform answers fail the task even if reuse increases. Retain the prior configuration in case the quality check fails.

#### Quiz

Warm requests become faster, but the number of matched prefix tokens stays at zero. Did the experiment confirm the cache hypothesis?

**Answer.** No. The predicted increase in reuse is absent. Compare the runs with reuse enabled and disabled. Inspect token boundaries and check for changes in queueing, input length or routing.

#### Tips

Set a rollback condition in advance. A faster answer that uses the wrong ticket fails the experiment.

### Isolating a quantization regression

In a separate **precision experiment**, the service can keep twice as many conversations active after quantization. In this example, latency still meets the target, but the quantized model confuses station codes that the original model handled correctly.

Compare the original and quantized models on identical prompts with the same generation settings. Check which tensors changed precision and, if calibration was used, whether the data included rare codes. If the error persists on an isolated request with a cold cache, investigate the conversion before changing the scheduler.

#### Quiz

Rare station codes fail even when the converted model runs alone. Which change would you test before tuning the scheduler?

**Answer.** Restore the original precision with the same prompt, tokenizer and generation settings. If accuracy returns, test representative calibration and per-layer precision exceptions on independent cases.

#### Tips

Keep a small regression suite of difficult codes. A capacity improvement is useful only if the operating point still meets its quality target.

### Transfer to a new traffic mix

A **workload shift** can move the bottleneck even at the same arrival rate. On a festival evening, passengers arrive at the usual rate but many ask for lengthy route explanations. A heat map of input and output lengths shows that prompts are still short while replies have grown longer. If time to first token stays steady while cache occupancy and streaming gaps rise, investigate decode and memory pressure first.

Compare active decode sequences, peak memory and acceptable replies per unit of cost using the same arrival schedule. Then test one change, such as lower-precision KV storage. Use a long itinerary with the transfer station specified near the start. Check whether the model still gives that station when asked about it at the end. Use both the timing and the recall test to decide whether to keep the change.

#### Quiz

On a third route, prompts are short and unique. The first token arrives promptly and accuracy is stable, but gaps between later tokens grow at peak load. What change would you test, and what result would make you reject it?

**Answer.** Compare the number of active sequences, the duration of each scheduler iteration and cache pressure at quiet and peak times. Replay peak traffic with a cap on active sequences. Reject the cap if long token gaps persist, fewer replies meet the service target or the queueing delay exceeds its budget. Distinct prompts can share a prefix, but reusing it mainly saves prefill work. Here the first token already arrives promptly.

#### Tips

Write down the symptom, the suspected stage, one predicted measurement and a rejection condition before the run. Keep quality and user-visible timing in the same decision.
