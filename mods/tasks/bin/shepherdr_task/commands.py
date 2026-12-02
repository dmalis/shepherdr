"""The task commands: a table of names. Each command is in the file of the module that owns it
(docs/specs/layers/3b-split-and-ports.md); cli.py reads them from here."""

from .effective_settings import cmd_config
from .needs import cmd_status, cmd_alert
from .task_records import cmd_where, cmd_list, cmd_show, cmd_state, cmd_archive, cmd_unarchive, cmd_rm
from .delivery import cmd_stop, cmd_reply, cmd_fix
from .merge_gate import cmd_merge, cmd_accept
from .review_ledger import cmd_reviewed, cmd_review_more, cmd_review
from .start_gate import cmd_add, cmd_setup_failed, cmd_start, cmd_edit, cmd_resume, cmd_switch
from .hand_in import cmd_ready
