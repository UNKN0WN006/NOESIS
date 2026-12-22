from services import billing


def send(event: str, status: int) -> None:
    print(f"[{event}] status={status}")


def retry_failed():
    return billing.reconcile([])
