# LLM Training and Inference Engineering

You type “Gate opens at” and a model continues with “noon.” Where did that word come from? Follow those words through a training example, a prompt and a request sharing a busy server. At each stage, ask what the system reads, what it changes and what it can reuse.

Start with the first lesson if you have used a prompt but have never trained or served a model. You can read everything here without writing code. Each question is a chance to try an explanation in your own words before revealing a worked answer. The station examples and timings are invented for reasoning.

If you already work with models, try three questions first. Can you explain why computing a gradient does not by itself change a weight? At the instant the first answer token is selected, which positions are already in the cache? Why might a four-bit model take longer to answer than an eight-bit one? Use the subject headings in Contents to revisit any uncertain step. The final station scenario brings these decisions together.

## 1. What changes when a model learns?

### Objective

Tell a change to the model apart from a change to the text it is reading.

### How it works

Imagine a station display that reads “The next train leaves from”. A large language model (LLM) can suggest a continuation. Its job at this instant is small. Given the pieces of text so far, it assigns scores to the pieces that could come next. Repeating that operation can produce an entire answer. A likely continuation can still give the wrong platform.

The model contains adjustable numbers called **weights**, also called parameters. During training, examples supply many chances to predict a missing next piece. Feedback from those predictions changes the weights. A saved set of weights is part of a **checkpoint**. A single example usually makes a small contribution to a later prediction alongside many other examples.

During **inference**, a program uses the saved model to process an input, called a prompt. Suppose the prompt says “Today the next train leaves from platform four.” The model can use “four” when answering a follow-up if that message is included in its input. The next passenger can receive a different answer from the same weights because their input is different. A timetable application that needs today's actual platform should supply up-to-date information.

![Two ways a station name can affect an answer](reference/diagrams/lesson-01.svg)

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

Read “A boat reached the bank” and “A teller reached the bank.” If “bank” uses the same token ID in both, its starting embedding is the same. A **transformer** updates these starting descriptions through a stack of layers. In a decoder, the part of this model that builds a prediction for what comes next, each position may draw on itself and earlier positions. A **causal mask** enforces that limit so a position cannot read the answer waiting to its right.

The mixing step is called **attention**. A head is one attention calculation with its own learned way of reading the input. Within one head, each position produces a query, a key and a value from its current description. Think of the query as the kind of information this position could use, the keys as features it can match against, and the values as the information it can draw in. These are learned numerical descriptions. The head gives different weights to the allowed values according to how their keys match the query. Several heads can pick up different relationships. In our two sentences, the earlier words supply different evidence for “bank.”

![One layer updates the description of bank](reference/diagrams/lesson-03.svg)

A **feed-forward network** then transforms each position's description separately. A nonlinear activation lets it respond differently to different combinations of features. A **residual connection** adds a layer's contribution to the description already traveling through the stack. **Normalization** controls the scale of the numbers within a layer. Layer order varies across model designs. Position information also enters the computation. For example, rotary position embeddings (RoPE) rotate components of queries and keys according to position so attention can use relative offsets.

In a dense model each token uses the same feed-forward weights in a given layer. In a **mixture of experts** (MoE) layer, a learned router sends that token through a selected subset of feed-forward networks and combines their contributions. An expert is a set of weights. It need not have a human-readable specialty. Fewer active weights per token can reduce computation while the whole collection still needs storage.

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

Take the training sequence “Gate opens at noon.” A **forward pass** runs the current weights on the visible context. At the position for “at,” the model produces a score for each possible next token. Suppose it puts most of its probability on “night” and very little on the observed token “noon.” The **loss** measures the penalty for the probability the model gave the observed target. Giving “noon” little probability carries a larger penalty than giving it high probability. Training combines the penalties across the scored positions.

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

**Mixed precision** uses different number formats for different operations. FP32 means 32-bit floating point. Two common 16-bit formats are FP16 and bfloat16 (BF16). BF16 covers roughly the range of FP32 with fewer fine distinctions. FP16 has a narrower range. Implementations may keep sensitive accumulations or optimizer state at higher precision. Loss scaling can help small gradients survive in FP16. A faster format still needs hardware support and a check that learning remains stable.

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

### Practice

If the user asks for a much longer answer to the identical prompt, which part of the ordinary request must repeat more often?

**Answer.** Decode must run for more generated positions. With the same prompt and no change in cache conditions, that alone does not lengthen the original prompt computation.

### Mental model

Each decode step reads the token chosen last time, extends the stored context and scores what could follow.

## 14. What makes a long context expensive?

### Objective

Explain which costs grow with a longer prompt and distinguish three ways to change attention.

### How it works

Consider a request with a page of text and one with a whole timetable archive. With full causal attention, later positions can draw on all earlier positions. During prefill, adding pages creates more positions to process and more pairs of positions that can interact. During decode, one new position has more past keys and values to consult. The KV cache stores keys and values for retained positions across attention layers. Several active long requests therefore compete for device memory even when they share the same model weights.

There are different ways to address the cost. **FlashAttention** changes how attention is computed. It works on tiles small enough to reuse in fast on-chip memory and combines partial results. This avoids writing a large intermediate table of attention scores out to slower device memory. For the same full-attention problem it still considers the allowed positions. It does not make the distant timetable entries invisible.

![Two different changes to attention](reference/diagrams/lesson-14.svg)

**Sliding-window attention** changes the pattern of access. Each position directly sees only a bounded recent span within such a layer. Stacking layers can carry information farther, and some architectures mix local and global layers. Whether an old fact can still affect a later answer depends on that design. Dropping the oldest cache entries arbitrarily in a model trained for full attention can change its answers.

Another design shares stored features. In **multi-head attention** each query head conventionally has its own key and value head. **Grouped-query attention** (GQA) lets several query heads share a key and value head. **Multi-query attention** (MQA) shares one key and value head among all query heads in the layer. Fewer distinct keys and values per position reduce cache size. The model architecture determines which sharing pattern is appropriate.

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

Consider how the cache is stored. Reserving one large contiguous region per request wastes capacity if answers finish early. A **paged cache** divides cache storage into fixed-size blocks. A small table maps consecutive pieces of a request's logical history to physical blocks that can be scattered in device memory. A request can grow by acquiring another free block. In systems that reuse only complete prefix blocks, a match ending halfway through a block may leave some common tokens to recompute.

![A shared beginning with two different endings](reference/diagrams/lesson-15.svg)

A cache is finite. **Eviction** frees a block for other work. **Offload** moves eligible state to a slower tier such as host memory, from which it can later be restored. A router can favor a worker that already has the right prefix. A long queue at that worker, or a slow transfer from another tier, can outweigh the saved prefill time. Include access boundaries in the reuse policy when serving different customers, and measure warm and cold requests separately.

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

A small draft model is one option. An **n-gram** proposer can find the latest group of tokens in earlier text and suggest what followed it before. Lookahead decoding can build and check candidate continuations through parallel guesses. **Medusa** uses additional prediction heads to propose branches; **EAGLE** uses learned intermediate model features to help draft continuations. These approaches differ in training, memory needs and verification policy. A cache for the original prompt and a proposer address different costs.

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

### Practice

A model loads easily but produces one token slowly, and the device spends much of that step reading weights. Would a larger memory capacity alone fix the measured wait?

**Answer.** Extra capacity helps a model fit. A bandwidth-limited step needs fewer bytes moved, better reuse or a faster path. Check that diagnosis at the intended batch size.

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

### Practice

A converter reports “activation-aware” and produces a weight-only model. Is that inconsistent?

**Answer.** A method can observe activations to decide how to round weights while continuing to use higher-precision activations during serving. What informs the conversion and what gets stored are separate decisions.

### Mental model

PTQ uses information available after training. QAT lets updates experience simulated rounding. Both need evaluation on the errors that matter to the intended use.

## 22. Matching low-precision formats to the device

### Objective

Read a low-precision model description and specify what must be verified before selecting it.

### How it works

A four-bit label tells you the number of bits in a code. Its interpretation depends on the format. **INT4** and **INT8** are integer formats commonly combined with a scale. In a floating-point format, some bits choose the magnitude range, known as the exponent, and others refine a value within that range. Within a given scale the spacing can grow for larger values. Two eight-bit floating-point (FP8) variants illustrate the trade. E4M3 devotes more bits to fine distinctions than E5M2, while E5M2 covers a wider range. Six-bit and four-bit floating-point formats make still tighter compromises. Support depends on the device and its software.

**Block scaling** lets a group share a scale. For example, MXFP4 uses groups of 32 values with a power-of-two scale. NVIDIA's NVFP4 uses groups of 16 values with an FP8 local scale and an additional scale for the tensor. The smaller groups and finer scale choices can represent local variation better at the cost of scale metadata. The formats have different layouts and require appropriate kernels. Four-bit NormalFloat (NF4) uses a different set of representative values designed for weights that cluster around a central value, with relatively few far from it.

![From a precision label to a defensible choice](reference/diagrams/lesson-22.svg)

**Quantized low-rank adaptation** (QLoRA) combines a quantized, frozen base model with trainable low-rank adapters. During adapter training the system can read the base weights in a compact format and perform arithmetic at higher precision. It saves base-weight memory while allowing the adapter to learn. It does not mean the entire training run, including gradients and optimizer state, uses four bits.

On a laptop a compact model might be the only candidate that fits. On a server the same file might require unpacking or conversion on every step. Compare memory at load and during long requests, first-token time, output pace and task quality against a higher-precision baseline. Match the prompt mix and concurrency. The smallest download and the fastest acceptable service can be different choices.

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

A framework expresses an operation such as multiplying a batch of input descriptions by learned weights. A **kernel** is a device program that executes work for an operation or part of it. A runtime chooses implementations for the model, device, shapes and precision. NVIDIA's cuBLAS supplies linear algebra routines, and cuDNN supplies optimized neural-network operations. A serving engine such as vLLM, SGLang or TensorRT-LLM coordinates model execution with work such as scheduling token steps and managing cached state. A service around the engine accepts requests and returns their outputs.

![The path from saved numbers to execution](reference/diagrams/lesson-23.svg)

**Kernel fusion** combines compatible operations so an intermediate result can be used immediately. Imagine applying a bias and then an activation. Separate kernels may write the intermediate values to device memory and read them back. A fused operation can avoid that round trip. **Graph capture** records a supported sequence of GPU operations and lets the runtime replay it with less launch overhead. Shape changes may require new captures or a fallback path. Fusion changes how work is grouped. Replay reduces the repeated cost of submitting work.

On an edge device, the runtime must also fit the tokenizer, model, cache and temporary buffers within local memory and energy limits. If a converted model fails on one device, inspect its supported operations and formats before interpreting the failure as a problem with the learned weights.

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

A simple static batch starts several requests together and leaves their slots occupied until the group finishes. A two-token answer can leave an idle slot beside a long answer. **Continuous batching** revisits membership at iteration boundaries. A finished request leaves and a waiting one can enter while others keep generating. The scheduler must budget both the number of tokens it can process in an iteration and the memory needed for each active request's growing cache.

![A slot becomes useful again](reference/diagrams/lesson-24.svg)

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

**Disaggregated serving** gives prefill and decode separate worker pools. A prefill worker processes the prompt, then the system transfers or exposes its key-value state to a decode worker. A system such as NVIDIA Dynamo can orchestrate routing and the handoff. This allows the pools to scale independently. In a quiet station with short prompts, doing both phases on one worker may avoid an expensive handoff. Under heavy document traffic, a prefill pool may protect decode workers from long interruptions. Check transfer time and the queue at *both* pools before deciding.

### Practice

A long delay appears between prompt processing on one server and the first decode step on another. Which new part of this layout deserves its own trace?

**Answer.** Trace the cache handoff and the decode queue separately. If the transfer or wait dominates, adding prefill capacity alone may increase pressure on the slow stage.

### Mental model

Replicas spread independent requests. Model parallelism divides work within a request. Phase separation moves the request itself from prompt processing to generation.

## 26. Measuring the wait a reader experiences

### Objective

Read a request timeline and name a measurement that can distinguish a slow prompt from a slow stream.

### How it works

Suppose a client sends a request at the start of a second. It sees its first output token 800 milliseconds later, its second at 850 milliseconds and its third at 900 milliseconds. In this synthetic trace each arrival contains one token. **Time to first token** (TTFT) is the client wait to that first token, here 800 milliseconds. The **inter-token latency** (ITL) is the gap between successive token arrivals, here 50 milliseconds for each observed gap. **End-to-end latency** covers the entire request through the chosen completion boundary. A final completion message may arrive after the last token.

![One invented client trace](reference/diagrams/lesson-26.svg)

A long first wait can include network transit, queueing, tokenization, prefill, first-token selection and buffering. It is not a direct timer around a GPU operation. A timestamp for the first network event might mark response headers or an empty event. Record the first content event and specify how buffered chunks are counted. For a one-token response there is no inter-token gap to measure.

**Throughput** reports work completed per unit of time, such as output tokens per second across the whole service. One busy server can produce many tokens per second while individual users wait in a queue. **Goodput** counts useful work that also meets stated criteria, for example correct replies within a service-level objective (SLO). Define the population and boundaries. A **percentile** describes an ordered set of observations. The median, or p50, describes the middle. At p95 about 95 percent are at or below the reported value. A slow p99 exposes waits near the high end. Small samples make extreme percentiles unstable.

A trace follows the stages of one request. A load test supplies many requests under a defined arrival pattern. Compare the same prompt and output lengths, arrival rate, streaming policy, cache warmth, hardware and model revision. Separate cold starts from warmed runs and repeat trials. An average over short prompts cannot answer how long the longest documents wait.

### Practice

A release lowers median TTFT but raises p95 and increases cancellations. Would you conclude that the service got faster for the passengers who need it most?

**Answer.** Inspect the delayed and cancelled requests, including whether cancelled ones were omitted from the reported timings. Compare long and short prompts at the same load and count responses meeting the actual objective.

### Mental model

Measure the wait before the first useful content, the pace of the stream and the number of acceptable completions. Each reveals a different failure.

## 27. Keeping a service responsive through change

### Objective

Plan a traffic increase or model rollout while accounting for startup, failure and the cost of useful responses.

### How it works

Starting a server takes time. It may need to allocate a worker, load weights, initialize kernels and warm common execution paths. Until it can serve a real request it should stay out of the ready pool. **Autoscaling** changes capacity as demand changes. Scaling all the way to zero saves idle capacity, but the next arrival may wait for a **cold start**. A warm spare costs money during quiet periods. Queue age, arrival rate, active tokens and memory pressure can explain a rush-hour delay better than average processor utilization alone.

The client contract matters too. **Server-sent events** (SSE) can deliver text updates over a response stream. A **WebSocket** lets both ends send messages over an open connection. **gRPC** (a remote procedure call framework) can support one-way or two-way streams. An asynchronous batch service instead accepts a job and lets the client collect results later. The person asking which platform to board needs an answer quickly. An overnight job that summarizes notices can prioritize total completions. A client cancellation should release work when the server can safely stop it. Retrying a partially streamed answer as though nothing was sent can duplicate text for the reader.

![A safe way to introduce a new revision](reference/diagrams/lesson-27.svg)

A **canary** sends a small portion of traffic to a new revision and compares it with the current one. A **blue-green deployment** keeps two environments so traffic can switch between them. Keep model, tokenizer, template, precision, adapter and runtime revisions identifiable. A readiness check can send a synthetic prompt and verify a useful answer. Restrict who can send requests, keep one customer's state isolated from others and collect timings or token counts without logging private prompts by default.

If a region fails, a fallback needs enough capacity and a compatible deployed revision in a permitted location. Interruptible, sometimes called spot, workers can suit retryable offline jobs better than long live streams. Weigh redundant capacity, data transfer, idle time and retries when comparing cost per acceptable completed answer. A cheap worker that repeatedly loses long jobs can increase that cost.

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

**Embeddings for retrieval** solve a different problem. A trained encoder can turn a query or passage into a list of numbers that describes it for comparison. **Pooling** combines position-level features into one representation, for instance by taking an appropriate average over actual tokens. One comparison called **cosine similarity** asks whether two representations point in similar directions. The scoring rule and pooling scheme must suit the trained encoder.

For a query about bicycle access, the service can retrieve nearby passages in that representation space, include selected passages in the prompt and then generate a response grounded in them. This is **retrieval-augmented generation** (RAG). Retrieval adds current evidence without updating the language model. A similar passage may concern the wrong station or date, so test retrieval relevance separately from the answer that follows.

### Practice

A passenger asks about a sign visible for half a second. The system samples one frame every two seconds and gives the wrong answer. What would you inspect before tuning the language model?

**Answer.** Inspect the actual frames supplied, their resolution and whether any shows the sign legibly. A text decoder cannot reliably recover evidence the input stage discarded.

### Mental model

An encoder makes input usable for a downstream job. Preserving the evidence for that job matters more than the file type or the length of the text question.

## 29. From speech to text and from text to sound or pictures

### Objective

Compare text generation with two different ways of producing continuous media.

### How it works

An **automatic speech recognition** (ASR) system turns audio into text. In an encoder-decoder design such as Whisper, the encoder processes audio features and the decoder generates a transcription. A long recording may need to be processed in chunks. Overlap or carried context can help resolve words at a boundary, although duplicate words must be reconciled. A timestamp says when words occurred. **Speaker diarization** estimates which speaker was active when. Producing an accurate transcript with anonymous speakers does not establish their real identities.

**Text-to-speech** (TTS) goes the other way. For example, a speech model can predict a spectrogram, a representation of sound energy across frequencies over time. A **vocoder** turns that representation into audio samples. A streaming system tries to make the first playable audio available promptly and keep later chunks arriving before playback runs out. **Real-time factor** compares processing duration with the audio duration. Generating ten seconds of speech in five seconds is faster than real time overall, yet a five-second initial wait would still feel slow in conversation.

![What gets refined or extended?](reference/diagrams/lesson-29.svg)

For images, consider **latent diffusion**. In a common text-to-image design, a text encoder represents the prompt. Generation begins with a noisy **latent**, a compact numerical representation. A denoising model and a scheduler repeatedly refine that latent while using the text as guidance. An image decoder, often part of a variational autoencoder (VAE), converts the final latent to pixels. The repeated steps change the representation of the image as a whole. They do not append one word or one pixel to a sentence.

Video diffusion also has to keep appearance and motion consistent across frames. More frames or greater resolution can increase memory pressure and the work of attention across space and time. Distillation can teach a model to produce an acceptable result in fewer denoising steps. Test visual fidelity and motion at the selected settings, since choosing fewer steps in an arbitrary model can harm the result.

### Practice

A voice assistant reports excellent text tokens per second yet the passenger hears long silences. Which observations would tell you more?

**Answer.** Measure time to first playable audio, later chunk arrival times and playback interruptions. Trace transcription, text generation and speech synthesis separately to find the gap.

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

### Practice

On a third route prompts are short and unique, the first token arrives promptly, later token gaps grow only under peak load, and factual accuracy is stable. What would you compare and what outcome would make you reject your idea?

**Answer.** Compare active sequence counts, scheduler iterations and cache pressure at quiet and peak times. Test one change such as a bounded active batch at the same arrivals. Keep it only if tail token gaps and acceptable completions improve without moving an unacceptable delay into the queue. A matching prefix is absent, so the second station's prefix-caching change has little basis here.

### Mental model

Use the symptom to locate a stage, propose a mechanism, and change one condition that mechanism predicts will matter. Judge the result using both task quality and the passenger's experience.
