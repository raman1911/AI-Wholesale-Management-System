"""PDF-style cards and Seaborn/Matplotlib charts for the inventory pages."""
import seaborn as sns
import streamlit as st
from matplotlib.figure import Figure

from database.stock_db import active_warehouses

BLUE, GREEN, AMBER, RED, GREY = "#2F6FED", "#1F9D6A", "#D68A23", "#D94A55", "#6B7A90"

def card(title):
    box = st.container(border=True)
    box.markdown(f"**{title}**")
    return box


def warehouse_box(column, company_id, label, key):
    """The chosen warehouse id. None means each product's own, also when there are no warehouses."""
    names = {w["warehouse_id"]: w["name"] for w in active_warehouses(company_id)}
    if not names:
        return None
    return column.selectbox(label, [None, *names], key=key,
                            format_func=lambda i: names.get(i, "Each product's own warehouse"))


def bar(box, title, data, colours=BLUE):
    """data is {label: number}. Draws a horizontal bar chart."""
    with box:
        st.markdown(f"**{title}**")
        if not data or not any(data.values()):
            st.caption("No data yet.")
            return
        labels = [str(k)[:22] for k in data]
        values = [float(v) for v in data.values()]
        figure = Figure(figsize=(5, max(2.2, 0.42 * len(labels) + 0.6)), layout="constrained")
        ax = figure.subplots()
        sns.barplot(x=values, y=labels, hue=labels, legend=False, ax=ax, orient="h",
                    palette=colours if isinstance(colours, list) else [colours] * len(labels))
        for container in ax.containers:
            ax.bar_label(container, fmt="{:,.0f}", padding=3, fontsize=8, color=GREY)
        sns.despine(ax=ax, left=True, bottom=True)
        ax.set(xticks=[], xlabel="", ylabel="")
        ax.tick_params(length=0, labelsize=8, colors=GREY)
        ax.margins(x=0.15)
        figure.patch.set_alpha(0)
        ax.patch.set_alpha(0)
        st.pyplot(figure)


def top(data, count=8):
    return dict(sorted(data.items(), key=lambda item: -item[1])[:count])