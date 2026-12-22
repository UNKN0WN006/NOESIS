from core.models import ItemCreate


def test_item_requires_name():
    try:
        ItemCreate(name="", quantity=1)
    except ValueError:
        return
    raise AssertionError("empty name accepted")
