from enum import Enum


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    DEFERRED = "deferred"
    DONE = "done"
    CANCELLED = "cancelled"
    ERROR = "error"
