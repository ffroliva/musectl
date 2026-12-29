"""Module: read the goals, scheduled tasks and connectors that Muse keeps for the account.

Other packages use only the names below; ``_`` files are private to the module.
Nothing here changes anything in Muse. One module holds the three because they share
the id rule, the reply rules and the transport, and nothing else.
"""

from musectl.account._model import (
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
    "show_connector",
    "show_goal",
]
