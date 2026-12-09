# Agent structure

Business Hub agents are small domain components. They inherit shared services
from `core.agent.BaseAgent`, receive the application context as `ctx`, and are
loaded through `agents/__init__.py`.

## Where things belong

```text
core/                  Shared runtime: BaseAgent, bus, database, approvals, LLM
agents/
  __init__.py          Agent class registry and categories
  <domain>_agent.py    One focused agent implementation per module
  AGENT_STRUCTURE.md   This guide
  agent_template.py    Copyable implementation starter (not registered)
tests/                 Tests for agent behavior and integration
```

Keep agent code focused on one domain. Put reusable infrastructure in `core/`
only when multiple agents need it. Keep command parsing and routing in
`core/orchestrator.py`; agents expose methods, while the orchestrator maps user
commands to those methods.

## Agent contract

An agent should:

1. Inherit `BaseAgent` and set a stable `name` plus a short `description`.
2. Accept `ctx` through the base class constructor.
3. Expose async domain methods for commands, messages, or scheduled work.
4. Use `self.ctx.db` for persisted domain data and the shared helpers for
   display, memory, messaging, approvals, and LLM access.
5. Handle expected external-service failures and give the user a useful
   fallback or error message.

Available helpers include `say`, `remember`, `recall`, `publish`, `act`, and
`_ask`. Override `topics()`, `on_message(msg)`, and/or `tick()` only when the
agent needs bus subscriptions or scheduled work. Set `interval` in seconds to
enable periodic `tick()` calls.

## Add an agent

1. Copy `agent_template.py` to a domain filename, such as
   `agents/inventory_agent.py`.
2. Rename the class, set its runtime `name` and `description`, and implement
   its domain methods.
3. Add the class to `_AGENT_MAP` in `agents/__init__.py` with its module path
   and category (`CORE`, `DEV_TEAM`, `PROPERTY`, or `INTEGRATIONS`).
4. If it needs a REPL command, add the command help text and route in
   `core/orchestrator.py`, then ensure its runtime name is used in the route.
5. Add focused coverage under `tests/` for the behavior and any persistence or
   routing you introduced.

The registry expects the class name to match the key and module path. An agent
not in `_AGENT_MAP` will not be instantiated at startup.

## Runtime shape

```text
user command -> Orchestrator -> ctx.agents[agent_name] -> agent method
                                      |                    |
                                      +-- shared Context --+--> DB / bus / gate / display / LLM
```

Use stable lowercase runtime names (for example `research`) because routes
address agents by those names. Keep Python class names in PascalCase (for
example `ResearchAgent`).
