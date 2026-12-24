from enum import StrEnum


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    DEFERRED = "deferred"
    DONE = "done"
    CANCELLED = "cancelled"
    ERROR = "error"
