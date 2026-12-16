"""Cooperative request cancellation shared by the engine and token generator."""
import time


class InferenceCancelledError(RuntimeError):
    pass


class InferenceTimeoutError(TimeoutError):
    pass


def check_request(cancelled=None, deadline=None):
    if cancelled is not None and cancelled.is_set():
        raise InferenceCancelledError("Đã dừng lượt chấm theo yêu cầu.")
    if deadline is not None and time.monotonic() >= deadline:
        raise InferenceTimeoutError("Lượt chấm vượt thời gian xử lý. Hãy giữ bản nháp và thử lại khi máy ít bận hơn.")
