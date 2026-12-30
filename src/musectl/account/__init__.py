"""Module: the goals, scheduled tasks, connectors and approvals that Muse keeps for the account.

Other packages use only the names below; ``_`` files are private to the module.
The only change is to pause or resume a task. One module holds the four because they
share the id rule, the reply rules and the transport, and nothing else.
"""

from musectl.account._actions import set_task_enabled
from musectl.account._model import (
    Approval,
    Approvals,
    Cadence,
    Connector,
    ConnectorAccount,
    ConnectorDetails,
    Goal,
    Goals,
    Task,
    TaskRun,
)
from musectl.account._reads import (
    RUNS_MAX,
    AccountPort,
    list_connectors,
    list_task_runs,
    show_connector,
    show_goal,
)
from musectl.account._replies import AccountReader

__all__ = [
    "RUNS_MAX",
    "AccountPort",
    "AccountReader",
    "Approval",
    "Approvals",
    "Cadence",
    "Connector",
    "ConnectorAccount",
    "ConnectorDetails",
    "Goal",
    "Goals",
    "Task",
    "TaskRun",
    "list_connectors",
    "list_task_runs",
    "set_task_enabled",
    "show_connector",
    "show_goal",
]
