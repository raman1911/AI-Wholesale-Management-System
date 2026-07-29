# AI Wholesale Management System

## Project Overview

AI Wholesale Management System is a business management application designed for wholesale businesses to manage their daily operations digitally.

The system helps manage companies, users, products, dealers, sales, purchases, inventory, reports, and AI-based predictions.

The application uses Machine Learning concepts to provide sales forecasting and product demand prediction.

---

# Features

## 1. User & Company Management

* Company registration
* Admin user creation
* Secure login system
* Company-wise data management

---

## 2. Product Management

* Add and manage products
* Track product stock
* Monitor inventory levels
* Maintain product details

---

## 3. Dealer Management

* Add dealer information
* Manage supplier details
* Track purchase-related information

---

## 4. Sales Management

* Create sales records
* Automatic bill number generation
* Customer information management
* Automatic stock reduction after sales

---

## 5. Purchase Management

* Record product purchases
* Manage dealer purchases
* Update inventory automatically

---

## 6. Dashboard

The dashboard provides:

* Total sales overview
* Total purchase overview
* Estimated profit
* Total products
* Total dealers
* Stock information
* Today's business summary
* Business alerts

---

# AI & Machine Learning Features

## 1. Sales Prediction

Machine Learning model used:

**Linear Regression**

The model predicts expected future sales revenue using previous sales data.

Input features:

* Date
* Quantity
* Selling price

Output:

* Predicted sales amount

---

## 2. Product Demand Prediction

The system predicts future product demand based on historical sales records.

It helps businesses understand:

* High demand products
* Low demand products
* Stock planning

---

## 3. AI Business Recommendations

The system provides basic AI-based suggestions such as:

* Best-selling products
* Stock alerts
* Demand-based recommendations

---

# Technologies Used

## Programming Language

* Python

## Frontend

* Streamlit

## Database

* MySQL

## Machine Learning

* Scikit-learn
* Linear Regression

## Data Processing

* Pandas
* NumPy

---

# Project Structure

```
AI_Wholesale_Management_System

│
├── app.py
│
├── database
│   ├── connection_db.py
│   ├── sales_db.py
│   ├── purchase_db.py
│   └── product_db.py
│
├── dashboard
│   ├── dashboard.py
│   └── pages
│
├── ml_models
│   ├── sales_prediction.py
│   ├── demand_prediction.py
│   └── recommendation.py
│
├── utils
│
├── requirements.txt
│
└── README.md
```

---

# Database Setup

The project uses MySQL database.

Database name:

```
wholesale_management
```

Import the provided file:

```
wholesale_management.sql
```

This file contains:

* Database tables
* Sample business data
* Sales records
* Purchase records
* Product information
* AI prediction history

---

# Installation Guide

## Step 1: Install Python

Install Python 3.10 or above.

Check installation:

```bash
python --version
```

---

## Step 2: Install Required Libraries

Open terminal inside project folder:

```bash
pip install -r requirements.txt
```

---

## Step 3: Configure Database

Open:

```
database/connection_db.py
```

Update MySQL credentials:

```python
host="localhost"
user="root"
password="your_password"
database="wholesale_management"
```

---

## Step 4: Run Application

Run:

```bash
streamlit run app.py
```

The application will open in browser:

```
http://localhost:8501
```

---

# Requirements

* Python 3.10+
* MySQL Server 8.0+
* Streamlit
* Scikit-learn
* Pandas
* NumPy

---

# Future Enhancements

Possible improvements:

* Advanced ML algorithms
* Sales trend visualization
* Customer behaviour analysis
* Deep learning based forecasting
* Cloud database integration
* Mobile application support

---

# Project Purpose

The main purpose of this project is to combine business management with basic Artificial Intelligence and Machine Learning concepts to help wholesale businesses make better decisions using data-driven insights.

---

# Author

AI & ML Student Project

Technology Stack:
Python | Streamlit | MySQL | Machine Learning
