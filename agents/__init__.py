"""
agents/__init__.py
------------------
Central registry for all Business Hub agents.

Categories
----------
CORE        — General-purpose agents (advisory, security, research, etc.)
DEV_TEAM    — AI dev pipeline (PM → Coder → Tester → Scribe → Deployer)
PROPERTY    — Property-management vertical (maintenance, invoices, scheduling, etc.)
INTEGRATIONS— External-service agents (GitHub, etc.)

Usage
-----
    from agents import get("ResearchAgent")
    from agents import by_category("PROPERTY")
    from agents import ALL, REGISTRY
"""

from __future__ import annotations

import importlib
import logging
from typing import Type

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Agent import map  {class_name: (module_path, category)}
# ---------------------------------------------------------------------------

_AGENT_MAP: dict[str, tuple[str, str]] = {
    # CORE
    "AdvisoryAgent":      ("agents.advisory",         "CORE"),
    "SecurityAgent":      ("agents.security",         "CORE"),
    "ResearchAgent":      ("agents.research_agent",   "CORE"),
    "MarketIntelAgent":   ("agents.marketintel_upgraded", "CORE"),
    "MarketingAgent":     ("agents.marketing_upgraded",   "CORE"),
    "RealEstateAgent":    ("agents.real_estate_agent",    "CORE"),
    "SalesAgent":         ("agents.sales",            "CORE"),
    "FinanceAgent":       ("agents.finance_upgraded", "CORE"),
    "LegalAgent":         ("agents.legal_upgraded",   "CORE"),
    "AutomationAgent":    ("agents.automation",       "CORE"),
    # DEV_TEAM
    "PMAgent":            ("agents.devteam_upgraded",  "DEV_TEAM"),
    "CoderAgent":         ("agents.devteam_upgraded",  "DEV_TEAM"),
    "TesterAgent":        ("agents.devteam_upgraded",  "DEV_TEAM"),
    "ScribeAgent":        ("agents.devteam_upgraded",  "DEV_TEAM"),
    "DeployerAgent":      ("agents.devteam_upgraded",  "DEV_TEAM"),
    # PROPERTY
    "MaintenanceMonitorAgent": ("agents.property",     "PROPERTY"),
    "InvoiceAnalystAgent":     ("agents.property",     "PROPERTY"),
    "PredictorAgent":          ("agents.property",     "PROPERTY"),
    "SchedulerAgent":          ("agents.property",     "PROPERTY"),
    "ReporterAgent":           ("agents.property",     "PROPERTY"),
    # INTEGRATIONS
    "GitHubAgent":        ("agents.github",      "INTEGRATIONS"),
    "GmailAgent":         ("agents.gmail_agent", "INTEGRATIONS"),
    # PHONE_BROKERAGE
    "ScoutAgent":         ("phones.scout.agent", "PHONE_BROKERAGE"),
    "AppraiserAgent":     ("phones.appraiser.agent", "PHONE_BROKERAGE"),
    "VerifierAgent":      ("phones.verifier.agent", "PHONE_BROKERAGE"),
    "WriterAgent":        ("phones.writer.agent", "PHONE_BROKERAGE"),
    "OutboxAgent":        ("phones.outbox.agent", "PHONE_BROKERAGE"),
    "RepliesAgent":       ("phones.replies.agent", "PHONE_BROKERAGE"),
    "DealDeskAgent":      ("phones.dealdesk.agent", "PHONE_BROKERAGE"),
    "BrokerAgent":        ("phones.broker.agent", "PHONE_BROKERAGE"),
}


def _load_agent(class_name: str) -> Type | None:
    """Import and return a single agent class by name. Returns None on failure."""
    module_path, _ = _AGENT_MAP[class_name]
    try:
        module = importlib.import_module(module_path)
        return getattr(module, class_name)
    except Exception as exc:
        logger.warning("Could not load agent %s from %s: %s", class_name, module_path, exc)
        return None


# ---------------------------------------------------------------------------
# Build registry at import time, skipping any broken modules gracefully
# ---------------------------------------------------------------------------

REGISTRY: dict[str, Type] = {}

for _name in _AGENT_MAP:
    _cls = _load_agent(_name)
    if _cls is not None:
        REGISTRY[_name] = _cls

# Flat list and category buckets
ALL: list[Type] = list(REGISTRY.values())

CATEGORIES: dict[str, list[Type]] = {}
for _name, (_mod, _cat) in _AGENT_MAP.items():
    if _name in REGISTRY:
        CATEGORIES.setdefault(_cat, []).append(REGISTRY[_name])

# Convenient named groups
CORE         = CATEGORIES.get("CORE", [])
DEV_TEAM     = CATEGORIES.get("DEV_TEAM", [])
PROPERTY     = CATEGORIES.get("PROPERTY", [])
INTEGRATIONS = CATEGORIES.get("INTEGRATIONS", [])
PHONE_BROKERAGE = CATEGORIES.get("PHONE_BROKERAGE", [])


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def get(name: str) -> Type:
    """Return an agent class by name. Raises KeyError if not found or failed to load."""
    if name not in REGISTRY:
        raise KeyError(
            f"Agent '{name}' not found. Available: {list(REGISTRY)}"
        )
    return REGISTRY[name]


def by_category(category: str) -> list[Type]:
    """Return all loaded agents in a given category."""
    return CATEGORIES.get(category.upper(), [])


def list_agents(verbose: bool = False) -> None:
    """Print all registered agents, optionally with their categories."""
    for cat, agents in CATEGORIES.items():
        print(f"\n[{cat}]")
        for cls in agents:
            line = f"  {cls.__name__}"
            if verbose and hasattr(cls, "description"):
                line += f" — {cls.description}"
            print(line)


__all__ = [
    "ALL", "REGISTRY", "CATEGORIES",
    "CORE", "DEV_TEAM", "PROPERTY", "INTEGRATIONS", "PHONE_BROKERAGE",
    "get", "by_category", "list_agents",
    *REGISTRY.keys(),
]
