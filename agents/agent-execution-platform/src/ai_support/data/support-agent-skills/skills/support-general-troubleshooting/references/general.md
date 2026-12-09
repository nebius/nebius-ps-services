# General investigation

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Use for unexplained failures/slowness and cross-domain localization. Freeze the user-visible operation, baseline, impact, workload and interval. Map the critical path: execution, queueing, communication, I/O and dependency waits; inspect affected/unaffected controls and recent changes.

Start at the implicated path and immediate dependencies. Use relevant utilization, saturation and errors as a screen, plus time-based evidence. Expand only for contradictory evidence, unknown dependencies or unexplained intermittency. A busy resource may be working efficiently; an idle resource may be waiting.

Select the next check for information gained, cost, risk and authority. Preserve negative results, confounders and evidence gaps. Propose one bounded specialist question once a domain-specific test can distinguish explanations. Do not delegate every subsystem or repeat a child's investigation. Code/infrastructure/mixed and mechanism/technology fit remain independent axes.

Read the actual target's official documentation for version-sensitive hypotheses. Keep the original acceptance oracle across handoffs. [Google SRE troubleshooting](https://sre.google/sre-book/effective-troubleshooting/) and [USE](https://www.brendangregg.com/usemethod.html) inform the method, not universal thresholds.
