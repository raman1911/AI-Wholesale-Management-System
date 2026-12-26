"""Boxes to split one payment into cash, UPI and so on."""
MODES = ["Cash", "UPI", "Card", "Bank transfer", "Cheque"]


def split_payment(st, key):
    st.caption("Enter the amount for each mode used. Leave others at 0.")
    parts = {}
    for column, mode in zip(st.columns(len(MODES)), MODES):
        amount = column.number_input(mode, min_value=0.0, key=f"{key}_{mode}")
        if amount:
            parts[mode] = round(amount, 2)
    return parts, round(sum(parts.values()), 2)