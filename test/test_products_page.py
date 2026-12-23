import dashboard.pages.products_page as products_page_module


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

    def warning(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def tabs(self, labels):
        return [DummyContext() for _ in labels]

    def form(self, *args, **kwargs):
        return DummyContext()

    def form_submit_button(self, *args, **kwargs):
        return False

    def text_input(self, *args, **kwargs):
        return ""

    def number_input(self, *args, **kwargs):
        if "value" in kwargs:
            return kwargs["value"]
        return kwargs.get("min_value", 0)

    def text_area(self, *args, **kwargs):
        return kwargs.get("value", "")

    def selectbox(self, *args, **kwargs):
        options = kwargs.get("options", args[1] if len(args) > 1 else [])
        return options[0] if options else None

    def dataframe(self, *args, **kwargs):
        pass

    def success(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def button(self, *args, **kwargs):
        return False

    def rerun(self):
        pass


def test_products_page_renders_product_table_without_name_error(monkeypatch):
    dummy_st = DummyStreamlit()
    monkeypatch.setattr(products_page_module, "st", dummy_st)
    monkeypatch.setattr(products_page_module, "get_low_stock_products", lambda company_id: [])
    monkeypatch.setattr(products_page_module, "get_products", lambda company_id, search="": [{
        "product_id": 1,
        "product_name": "Widget",
        "category": "Tools",
        "brand": "BrandX",
        "unit": "pcs",
        "purchase_price": 10.0,
        "selling_price": 15.0,
        "stock_quantity": 5,
        "minimum_stock": 2,
        "description": "demo",
    }])
    monkeypatch.setattr(products_page_module, "add_product", lambda *args, **kwargs: None)
    monkeypatch.setattr(products_page_module, "delete_product", lambda *args, **kwargs: False)
    monkeypatch.setattr(products_page_module, "update_product", lambda *args, **kwargs: False)

    products_page_module.products_page(1)

    assert True
