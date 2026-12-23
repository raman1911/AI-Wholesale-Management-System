import dashboard.pages.reports_page as reports_page_module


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

    def info(self, *args, **kwargs):
        pass

    def metric(self, *args, **kwargs):
        pass

    def divider(self):
        pass

    def bar_chart(self, *args, **kwargs):
        pass

    def dataframe(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def success(self, *args, **kwargs):
        pass


def test_reports_page_handles_supplier_summary(monkeypatch):
    dummy_st = DummyStreamlit()
    monkeypatch.setattr(reports_page_module, "st", dummy_st)
    monkeypatch.setattr(reports_page_module, "get_sales_orders", lambda company_id: [])
    monkeypatch.setattr(reports_page_module, "get_purchase_orders", lambda company_id: [{
        "product_name": "Widget",
        "quantity": 5,
        "total_amount": 100,
        "dealer_name": "Supplier 1",
    }])
    monkeypatch.setattr(reports_page_module, "get_products", lambda company_id: [])
    monkeypatch.setattr(reports_page_module, "get_dealers", lambda company_id: [])

    reports_page_module.reports_page(1)

    assert True
