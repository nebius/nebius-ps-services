# Lab 01: Compare two cases

Check two proposed results from the same sorting task. Decide which result
preserves every input card and show why a count alone can miss an error.

## Before you start

Read **Inputs and results**. You can do this core activity on paper.
The cards have distinct numbers. The example results are hypothetical.

## Concepts and code path

The rule places the cards in increasing order. Each card must appear once.
Compare the result with the input to check membership, then read adjacent
pairs to check the order.

## Run the experiment

1. Write down the input sequence `4, 1, 3, 2`.
2. Check result A, which reads `1, 2, 3, 4`. Mark each matching input card once.
3. Reset the marks. Check result B, which reads `1, 2, 2, 4`.
4. For each result, record its length, missing cards, repeated cards and any
   adjacent pair that breaks increasing order.

## Check your results

Both results have four cards. A passes every check. B repeats card 2 and
omits card 3. The repeated pair also breaks strictly increasing order.

## Investigate the behavior

Would checking only for pairs in descending order catch the error in B?
Explain which other check would still identify the missing card.

## If something goes wrong

If B looks correct, cross out each input card as you match it. The second
2 has no match. The 3 remains on the page.

## Takeaways and next step

A tie can pass a check for descending pairs. Matching each card once exposes
the loss. Try a stack with two cards labeled 2 and decide how the expected
counts change. Then use **Controlled comparisons** to plan a timing test.
