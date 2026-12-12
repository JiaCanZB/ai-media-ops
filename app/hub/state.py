"""任务状态机：非法流转直接拒绝，避免任务被"随手改状态"。"""

QUEUED = "queued"
RUNNING = "running"
SUPER_BLOCKED = "super_blocked"
AWAITING_REVIEW = "awaiting_review"
APPROVED = "approved"
REJECTED = "rejected"
DONE = "done"
FAILED = "failed"
DEAD_LETTER = "dead_letter"
CANCELLED = "cancelled"

TRANSITIONS: dict[str, set[str]] = {
    QUEUED: {RUNNING, CANCELLED},
    RUNNING: {AWAITING_REVIEW, SUPER_BLOCKED, DONE, FAILED},
    AWAITING_REVIEW: {APPROVED, REJECTED},
    APPROVED: {DONE, QUEUED},
    REJECTED: {QUEUED, CANCELLED},
    FAILED: {QUEUED, DEAD_LETTER},
    SUPER_BLOCKED: set(),
    DEAD_LETTER: set(),
    DONE: set(),
    CANCELLED: set(),
}

TERMINAL = {DONE, DEAD_LETTER, CANCELLED, SUPER_BLOCKED}


class IllegalTransition(Exception):
    pass


def can_transition(src: str, dst: str) -> bool:
    return dst in TRANSITIONS.get(src, set())


def assert_transition(src: str, dst: str) -> None:
    if not can_transition(src, dst):
        raise IllegalTransition(f"非法状态流转：{src} -> {dst}")
