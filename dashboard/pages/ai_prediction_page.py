import streamlit as st
import pandas as pd
from datetime import date

from ml_models.sales_prediction import predict_sales
from ml_models.demand_prediction import predict_product_demand
from ml_models.recomdation import generate_business_recommendations

from database import get_products
from database.sales_prediction_db import save_sales_prediction
from database.demand_prediction_db import save_demand_prediction
from database.sales_prediction_db import get_sales_predictions
from database.demand_prediction_db import get_demand_predictions

def ai_prediction_page():

    st.title("🤖 AI Sales Prediction")

    user = st.session_state.get("user")
    company_id = user.get("company_id") if user else None

    if not company_id:
        st.warning("Company context missing. Please login again.")
        return

    products = get_products(company_id)

    if not products:
        st.info("Please add products before using AI prediction.")
        return

    tab1, tab2, tab3, tab4 = st.tabs(
        ["💰 Sales Prediction", "📦 Demand Prediction", "🧠 AI Recommendations", "📜 Prediction History"]
    )

    with tab1:
        st.subheader("💰 Predict Future Sales Revenue")

        product_options = {
            f"{p['product_id']} - {p['product_name']}": p
            for p in products
        }

        selected_product = st.selectbox(
            "Select Product",
            list(product_options.keys()),
            key="sales_product"
        )

        product = product_options[selected_product]

        quantity = st.number_input(
            "Expected Quantity",
            min_value=1,
            value=1,
            key="sales_quantity"
        )

        selling_price = st.number_input(
            "Selling Price",
            min_value=0.0,
            step=0.01,
            key="sales_price"
        )

        prediction_date = st.date_input(
            "Prediction Date",
            value=date.today(),
            key="sales_date"
        )

        if st.button("Predict Sales"):
            predicted_sales = predict_sales(
                company_id,
                prediction_date.day,
                prediction_date.month,
                prediction_date.year,
                quantity,
                selling_price
            )

            if predicted_sales is None:
                st.warning("Not enough sales history for prediction.")

            else:
                st.success("Prediction Completed")

                st.metric(
                    "Expected Sales Amount",
                    f"₹ {predicted_sales:,.2f}"
                )

                saved = save_sales_prediction(
                    company_id,
                    product["product_id"],
                    prediction_date,
                    quantity,
                    selling_price,
                    predicted_sales
                )

                if saved:
                    st.success("Prediction saved successfully.")

                else:
                    st.warning("Prediction generated but not saved.")

                st.info(
                    f"""
                    Product : {product['product_name']}
                    Expected Quantity : {quantity}
                    Expected Revenue : ₹ {predicted_sales:,.2f}"""
                )

    with tab2:
        st.subheader("📦 Predict Product Demand")

        demand_product = st.selectbox(
            "Select Product",
            [
                f"{p['product_id']} - {p['product_name']}"
                for p in products
            ],
            key="demand_product"
        )

        forecast_date = st.date_input(
            "Forecast Date",
            value=date.today(),
            key="forecast_date"
        )

        if st.button("Predict Demand"):
            product_id = int(demand_product.split(" - ")[0])

            demand = predict_product_demand(
                company_id,
                product_id,
                forecast_date.day,
                forecast_date.month,
                forecast_date.year
            )

            if demand is None:
                st.warning("Not enough sales history for this product.")

            else:
                st.success("Prediction Completed")

                st.metric(
                    "Expected Demand",
                    f"{demand} Units"
                )

                saved = save_demand_prediction(
                    company_id,
                    product_id,
                    forecast_date,
                    demand
                )

                if saved:
                    st.success("Demand prediction saved successfully.")

                else:
                    st.warning("Prediction generated but not saved.")

                if demand > 100:
                    st.success("AI Suggestion: High demand expected. Increase stock.")

                elif demand > 50:
                    st.info("AI Suggestion: Moderate demand expected.")

                else:
                    st.warning("AI Suggestion: Low demand expected.")

    with tab3:
        st.subheader("🧠 AI Business Recommendations")
        st.caption("AI analyzes sales and inventory data to suggest business actions.")

        if st.button("Generate AI Suggestions"):
            recommendations = generate_business_recommendations(company_id)

            for recommendation in recommendations:
                st.info(recommendation)

    with tab4:
        st.subheader("📜 AI Prediction History")
        st.caption("Previous sales and demand predictions")

        st.write("### 💰 Sales Prediction History")

        sales_history = get_sales_predictions(company_id)

        if sales_history:
            sales_history_df = pd.DataFrame(sales_history)

            st.dataframe(
                sales_history_df,
                use_container_width=True
            )

        else:
            st.info("No sales predictions available.")

        st.divider()

        st.write("### 📦 Demand Prediction History")

        demand_history = get_demand_predictions(company_id)

        if demand_history:
            demand_history_df = pd.DataFrame(demand_history)

            st.dataframe(
                demand_history_df,
                use_container_width=True
            )

        else:
            st.info("No demand predictions available.")