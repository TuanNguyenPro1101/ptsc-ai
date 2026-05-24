# ORCA Shared Agent Memory

Structured engineering memory for multi-agent collaboration. This is the queryable
version of MEMORY.md — agents can retrieve relevant context before making decisions.

## Structure

```
memory/
├── README.md
├── store.py               # Memory retrieval API
├── decisions/             # Locked architecture decisions (durable)
│   └── *.md
├── incidents/             # Post-mortems and resolution patterns
│   └── *.md
├── learnings/             # Hard-won engineering learnings
│   └── *.md
├── patterns/              # Proven implementation patterns
│   └── *.md
└── anti-patterns/         # Known failure modes to avoid
    └── *.md
```

## Usage by Agents

```python
from memory.store import MemoryStore

memory = MemoryStore()

# Search for relevant context before making a decision
results = memory.search("template-scoped SQL generation")
# Returns: relevant decisions, patterns, anti-patterns

# Record a new learning
memory.record_learning(
    title="Non-heavy templates need LLM SQL path",
    context="Deterministic builders assume fact_project_finance exists",
    resolution="Gate with _is_heavy_industry(); return None for non-heavy",
    tags=["template", "sql", "planner"],
)
```

## Memory Categories

- **decisions/**: Locked choices that should not be revisited without explicit approval
- **incidents/**: Bugs, outages, misroutes — what happened, why, how it was fixed
- **learnings/**: Reusable insights from debugging, implementation, review
- **patterns/**: Proven code patterns that should be followed
- **anti-patterns/**: Approaches that failed or are explicitly forbidden
