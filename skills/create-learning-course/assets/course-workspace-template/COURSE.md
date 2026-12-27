# Reasoning from observations

<!-- markdownlint-configure-file {"MD024":{"siblings_only":true}} -->

A sorting team wants to know whether a new rule saves time. First check
the result of each run. Then decide whether the runs are comparable.

## 1. Process inputs and controlled comparisons

### Objective

Decide whether a **controlled comparison** supports a claim about a process.

### Inputs and results

An **input** is what a process receives. The **result** is what it produces.
A sorting rule takes a stack of cards and returns them in order. To check
the result, verify both the order and the contents. An ordered stack can
still be missing a card.

![The arrows trace the input through the process to the result and its check.](tools/assets/diagram-example.svg)

[Lab 01: Compare two cases](reference/labs/lab-01.md)

#### Quiz

A sorter returns 50 cards in order. How can you verify that it kept every card?

**Answer.** Compare the card identifiers and their counts before and after
sorting. One duplicated card could hide the loss of another while leaving
the total at 50.

#### Tips

Save a copy of the input before sorting. Otherwise the check may compare the
result with itself.

### Controlled comparisons

A **controlled comparison** changes one factor while holding other relevant
conditions fixed. Compare the new rule with the original rule, your
**baseline**, using the same cards in the same starting order. A nearly
sorted stack may take less time even with the original rule.

#### Quiz

The new rule finished sooner on a smaller stack. How would you test whether
the rule saved time?

**Answer.** Time both rules on copies of the same stack in the same order.
That removes stack size and starting order as competing explanations. Check
both results before comparing times.

#### Tips

Alternate which rule runs first across trials. This helps reveal whether the
sorter gets faster with practice.

### References

1. [{Public source used for this lesson}]({public-url})
