"""
Phone-brokering vertical for the hub. Each agent lives in its own folder with
code (agent.py), docs (README.md, use_cases.md) and the data it reads (data/).
"""
FOLDERS = ["scout", "appraiser", "verifier", "writer", "outbox", "replies", "dealdesk", "broker"]

AGENTS: list = []   # filled in as each agent is built (see the bottom of this file)

from phones.scout.agent import ScoutAgent  # noqa: E402
from phones.appraiser.agent import AppraiserAgent  # noqa: E402
from phones.verifier.agent import VerifierAgent  # noqa: E402

from phones.writer.agent import WriterAgent  # noqa: E402
from phones.outbox.agent import OutboxAgent  # noqa: E402

from phones.replies.agent import RepliesAgent  # noqa: E402
from phones.dealdesk.agent import DealDeskAgent  # noqa: E402
from phones.broker.agent import BrokerAgent  # noqa: E402

AGENTS.extend([ScoutAgent, AppraiserAgent, VerifierAgent, WriterAgent, OutboxAgent, RepliesAgent, DealDeskAgent, BrokerAgent])
