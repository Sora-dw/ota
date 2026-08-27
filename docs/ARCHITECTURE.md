# Architecture

## Design goal

The platform demonstrates where probabilistic planning ends and deterministic control begins in an industrial Agent application.

## Components

- `AIService`: converts a natural-language goal into structured candidate steps. Rules mode provides an offline baseline.
- `AgentWorkflow`: owns lifecycle, grounding, policy validation, plan digests, approval, bounded replanning and trace events.
- `ExecutionEngine`: executes catalog commands against adapters and evaluates expected responses.
- `PlatformStore`: in-process command/device/flow state used by the demo execution engine.
- `SQLiteAgentRepository`: durable Agent run, approval, plan and trace storage.
- `EventBus`: live execution events for the Streamlit console.

## State transitions

```text
create -> pending_approval -> approved -> running -> succeeded
                                      |          -> pending_approval (one recovery plan)
                                      |          -> failed
                 -> rejected
```

Every plan version has a canonical SHA-256 digest. Approval is bound to that digest. A recovery plan increments the version, changes the digest and clears the previous approval.

## Trust boundaries

1. Natural-language input and model output are untrusted.
2. A valid plan must reference an existing device and catalog command.
3. Command parameters are type-checked and allowlisted before rendering.
4. Agent v1 accepts only Mock devices.
5. Execution requires a human approval matching the current plan digest.
6. Execution output is evidence, not a trusted instruction to the Agent.

## Why a single Agent

The task is one bounded workflow with shared state. Multiple agents would add coordination and evaluation complexity without improving the interview demonstration. Specialized agents can be introduced only after a measurable single-Agent baseline exists.
