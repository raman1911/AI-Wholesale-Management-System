import dashboard.pages.home_page as home_page_module


class DummyContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class DummyStreamlit:
    def __init__(self):
        self.session_state = {"user": {"company_id": 1}}

    def title(self, *args, **kwargs):
        pass

    def caption(self, *args, **kwargs):
        pass

    def tabs(self, labels):
        return [DummyContext() for _ in labels]

    def columns(self, count):
        return [DummyContext() for _ in range(count)]

    def subheader(self, *args, **kwargs):
        pass

    def metric(self, *args, **kwargs):
        pass

    def divider(self):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def success(self, *args, **kwargs):
        pass

    def write(self, *args, **kwargs):
        pass

    def dataframe(self, *args, **kwargs):
        pass


def test_home_page_handles_purchase_data_without_sales(monkeypatch):
    dummy_st = DummyStreamlit()
    monkeypatch.setattr(home_page_module, "st", dummy_st)
    monkeypatch.setattr(home_page_module, "get_sales_orders", lambda company_id: [])
    monkeypatch.setattr(home_page_module, "get_purchase_orders", lambda company_id: [{
        "bill_number": "PUR-100",
        "dealer_name": "Supplier 1",
        "product_name": "Soap",
        "quantity": 5,
        "total_amount": 100,
        "purchase_date": "2026-10-01",
    }])
    monkeypatch.setattr(home_page_module, "get_products", lambda company_id: [])
    monkeypatch.setattr(home_page_module, "get_dealers", lambda company_id: [])

    home_page_module.home_page(1)

    assert True
