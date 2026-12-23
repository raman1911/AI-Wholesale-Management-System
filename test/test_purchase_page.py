import dashboard.pages.purchases_page as purchases_page_module


class DummyContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class DummySessionState(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as error:
            raise AttributeError(name) from error

    def __setattr__(self, name, value):
        self[name] = value


class DummyStreamlit:
    def __init__(self):
        self.session_state = DummySessionState()
        self.messages = []

    def title(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        self.messages.append(args[0])

    def tabs(self, labels):
        return [DummyContext() for _ in labels]

    def info(self, *args, **kwargs):
        pass

    def form(self, *args, **kwargs):
        return DummyContext()

    def text_input(self, *args, **kwargs):
        return ""

    def selectbox(self, *args, **kwargs):
        options = kwargs.get("options", args[1] if len(args) > 1 else [])
        return options[0] if options else ""

    def number_input(self, *args, **kwargs):
        return kwargs.get("value", kwargs.get("min_value", 0))

    def date_input(self, *args, **kwargs):
        return kwargs.get("value")

    def form_submit_button(self, *args, **kwargs):
        return False

    def dataframe(self, *args, **kwargs):
        pass

    def success(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def rerun(self):
        pass


def test_purchase_page_uses_company_id_argument_when_session_missing(monkeypatch):
    dummy_st = DummyStreamlit()
    monkeypatch.setattr(purchases_page_module, "st", dummy_st)
    monkeypatch.setattr(purchases_page_module, "get_products", lambda company_id: [{
        "product_id": 1,
        "product_name": "Parle-G Biscuits",
        "purchase_price": 27.5,
    }])
    monkeypatch.setattr(purchases_page_module, "get_dealers", lambda company_id: [{
        "dealer_id": 1,
        "dealer_name": "Punjab FMCG Distributors",
    }])
    monkeypatch.setattr(purchases_page_module, "get_purchase_orders", lambda company_id, search=None: [])

    purchases_page_module.purchase_page(7)

    assert "Company context is missing. Please login again." not in dummy_st.messages
    assert dummy_st.session_state["purchase_price"] == 27.5
