# Frozen Configuration
Benchmark: CooperBench 0.0.29
Agent harness: mini_swe_agent_v2
Model: anthropic/claude-haiku-4-5-20251001
Provider: Anthropic direct API
Backend: docker (local), Docker Engine 29.7.2
Host: WSL 2, Ubuntu 24.04 LTS
Concurrency: 1
Eval concurrency: 1
Repository: pallets_jinja_task (single repository)
Tasks: 1465, 1559, 1621
Subset: 24 feature pairs, random.sample with seed 42 from 135 available pairs
Subset file: subset_24.json
Primary metric: both_passed from eval.json
Frozen on: 26 Aug 2026

NOTE: These values must not change between C0, C1, C2 and Ref.
