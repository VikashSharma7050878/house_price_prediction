import streamlit as st
import pandas as pd
import numpy as np
import joblib
import matplotlib.pyplot as plt
import plotly.graph_objects as go
import mysql.connector
from mysql.connector import Error
import hashlib
from datetime import datetime
from decimal import Decimal

# ────────────────────────────────────────────────────────────────────────────────
# FIX 1: Move HARDCODED_USERS to top — referenced in page functions defined below
HARDCODED_USERS = {"admin": "admin123", "demo": "demo"}

# ────────────────────────────────────────────────────────────────────────────────
# Database Configuration (XAMPP)
DB_CONFIG = {
    'host': 'localhost',
    'database': 'house_pro',
    'user': 'root',
    'password': ''
}

# ────────────────────────────────────────────────────────────────────────────────
# Database Functions
def get_db_connection():
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        return conn
    except Error as e:
        st.error(f"Database connection error: {e}")
        return None

def init_database():
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                username VARCHAR(100) UNIQUE NOT NULL,
                password VARCHAR(255) NOT NULL,
                full_name VARCHAR(200),
                email VARCHAR(200),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migration: add full_name / email if the table already existed without them
        for col, definition in [("full_name", "VARCHAR(200)"), ("email", "VARCHAR(200)")]:
            cursor.execute("""
                SELECT COUNT(*) FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME   = 'users'
                  AND COLUMN_NAME  = %s
            """, (col,))
            if cursor.fetchone()[0] == 0:
                cursor.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS saved_houses (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_id INT,
                lot_area INT,
                overall_cond INT,
                garage_area INT,
                full_bath INT,
                bedroom_abv_gr INT,
                kitchen_qual VARCHAR(50),
                bsmt_qual VARCHAR(50),
                bldg_label VARCHAR(100),
                bldg_key VARCHAR(50),
                price DECIMAL(12,2),
                price_lo DECIMAL(12,2),
                price_hi DECIMAL(12,2),
                saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.commit()
        cursor.close()
        conn.close()
        return True
    return False

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def register_user(username, password, full_name, email):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            hashed_pw = hash_password(password)
            cursor.execute(
                "INSERT INTO users (username, password, full_name, email) VALUES (%s, %s, %s, %s)",
                (username, hashed_pw, full_name, email)
            )
            conn.commit()
            return True, "Registration successful!"
        except Error as e:
            if "Duplicate entry" in str(e):
                return False, "Username already exists!"
            return False, f"Registration failed: {e}"
        finally:
            cursor.close()
            conn.close()
    return False, "Database connection failed"

def login_user(username, password):
    """Returns (user_dict, None) on success, or (None, error_message) on failure."""
    conn = get_db_connection()
    if not conn:
        return None, "Could not connect to the database. Please try again."
    cursor = conn.cursor(dictionary=True)
    try:
        hashed_pw = hash_password(password)
        # Step 1: verify the username exists first (gives clearer feedback)
        cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
        if not cursor.fetchone():
            return None, "No account found with that username. Please register first."
        # Step 2: verify password
        cursor.execute(
            "SELECT id, username, full_name, email FROM users "
            "WHERE username = %s AND password = %s",
            (username, hashed_pw)
        )
        user = cursor.fetchone()
        if user:
            return user, None
        return None, "Incorrect password. Please try again."
    except Error as e:
        return None, f"Database error during login: {e}"
    finally:
        cursor.close()
        conn.close()

def save_house_to_db(user_id, house_data):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO saved_houses
                (user_id, lot_area, overall_cond, garage_area, full_bath, bedroom_abv_gr,
                 kitchen_qual, bsmt_qual, bldg_label, bldg_key, price, price_lo, price_hi)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                user_id, house_data['lot_area'], house_data['overall_cond'],
                house_data['garage_area'], house_data['full_bath'], house_data['bedroom_abv_gr'],
                house_data['kitchen_qual'], house_data['bsmt_qual'], house_data['bldg_label'],
                house_data['bldg_key'], house_data['price'], house_data['price_lo'],
                house_data['price_hi']
            ))
            conn.commit()
            return True
        except Error as e:
            st.error(f"Error saving house: {e}")
            return False
        finally:
            cursor.close()
            conn.close()
    return False

# FIX 2: Convert MySQL Decimal/datetime → native Python types to prevent
#         Plotly JSON serialization crashes and pandas dtype warnings.
def _sanitize_house_row(house: dict) -> dict:
    """Convert Decimal and datetime fields from MySQL to Python-native types."""
    for key in ('price', 'price_lo', 'price_hi'):
        if key in house and house[key] is not None:
            house[key] = float(house[key])
    if 'saved_at' in house and isinstance(house['saved_at'], datetime):
        house['saved_at'] = str(house['saved_at'])
    return house

def load_user_houses(user_id):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT * FROM saved_houses WHERE user_id = %s ORDER BY saved_at DESC",
                (user_id,)
            )
            houses = cursor.fetchall()
            # FIX 2 applied here
            return [_sanitize_house_row(h) for h in houses]
        except Error as e:
            st.error(f"Error loading houses: {e}")
            return []
        finally:
            cursor.close()
            conn.close()
    return []

def delete_house_from_db(house_id, user_id):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "DELETE FROM saved_houses WHERE id = %s AND user_id = %s",
                (house_id, user_id)
            )
            conn.commit()
            return True
        except Error as e:
            st.error(f"Error deleting house: {e}")
            return False
        finally:
            cursor.close()
            conn.close()
    return False

def delete_all_user_houses(user_id):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM saved_houses WHERE user_id = %s", (user_id,))
            conn.commit()
            return True
        except Error as e:
            st.error(f"Error deleting houses: {e}")
            return False
        finally:
            cursor.close()
            conn.close()
    return False

def check_and_create_demo_user():
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT id FROM users WHERE username = 'demo'")
            if not cursor.fetchone():
                hashed_pw = hash_password("demo123")
                cursor.execute(
                    "INSERT INTO users (username, password, full_name, email) VALUES (%s, %s, %s, %s)",
                    ("demo", hashed_pw, "Demo User", "demo@example.com")
                )
                conn.commit()
        except Error:
            pass
        finally:
            cursor.close()
            conn.close()

# ────────────────────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="House Price Predictor",
    page_icon="🏠",
    layout="wide",
    initial_sidebar_state="expanded",
)

try:
    if init_database():
        db_available = True
        check_and_create_demo_user()
    else:
        db_available = False
        st.warning("⚠️ Database not available. Using session storage only.")
except Exception as e:
    db_available = False
    st.warning(f"⚠️ Database not available: {e}. Using session storage only.")

# ────────────────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
.stApp { background-color: #000000; }
#MainMenu, footer { visibility: hidden; }
.price-banner {
    background: #1a1a1a;
    border-radius: 16px;
    border: 1px solid #333333;
    padding: 1.5rem 2rem;
    margin-bottom: 1.25rem;
}
.price-label  { font-size: 13px; color: #aaa; margin-bottom: 4px; }
.price-amount { font-size: 38px; font-weight: 700; color: #4CAF50; letter-spacing: -0.5px; }
.price-range  { font-size: 13px; color: #888; margin-top: 4px; }
.factor-card {
    background: #f9f9f7;
    border: 1px solid #e8e8e4;
    border-radius: 12px;
    padding: 0.85rem 1rem;
    margin-bottom: 0.5rem;
}
.factor-name { font-size: 11px; color: #999; text-transform: uppercase; letter-spacing: 0.04em; }
.factor-val  { font-size: 15px; font-weight: 600; color: #111; margin: 3px 0 6px; }
.bar-bg      { background: #eee; border-radius: 999px; height: 5px; }
.bar-fill    { background: #1a6fd4; border-radius: 999px; height: 5px; }
.section-title {
    font-size: 13px;
    font-weight: 600;
    color: #999;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin: 1.2rem 0 0.5rem;
}
div[data-testid="stSlider"] label { font-weight: 500 !important; }
</style>
""", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────────
# Load model
# FIX 3: Always initialise bldgtype_to_code so it's never undefined,
#         even if the model files are missing.
@st.cache_resource
def load_model():
    model = joblib.load("simple_price_model_with_type.pkl")
    bldgtype_codes = joblib.load("bldgtype_mapping.pkl")
    return model, bldgtype_codes

try:
    model, bldgtype_to_code = load_model()
    model_loaded = True
except Exception:
    model_loaded = False
    bldgtype_to_code = {}          # FIX 3: safe fallback — prevents NameError
    st.warning("⚠️ Model files not found — running in demo mode with approximate estimates.")

# ────────────────────────────────────────────────────────────────────────────────
# Mappings
kitchen_map = {"Poor": 0, "Fair": 1, "Average": 2, "Good": 3, "Excellent": 4}
bsmt_map    = {"No Basement": 0, "Poor": 1, "Fair": 2, "Average": 3, "Good": 4, "Excellent": 5}
bldg_labels = {
    "Single Family (1Fam)":           "1Fam",
    "Townhouse End Unit (TwnhsE)":    "TwnhsE",
    "Townhouse (Twnhs)":              "Twnhs",
    "Duplex (Duplex)":                "Duplex",
    "2-Family Conversion (2fmCon)":   "2fmCon",
}

# ────────────────────────────────────────────────────────────────────────────────
def predict_price(lot, cond, garage, bath, bed, kitchen_code, bsmt_code, bldg_code):
    if model_loaded:
        X = pd.DataFrame([[lot, kitchen_code, cond, bsmt_code, garage, bath, bed, bldg_code]],
                         columns=["LotArea", "KitchenQual", "OverallCond", "BsmtQual",
                                  "GarageArea", "FullBath", "BedroomAbvGr", "BldgType_code"])
        return float(model.predict(X)[0])
    else:
        bldg_mult = {"1Fam": 1.0, "TwnhsE": 0.92, "Twnhs": 0.88, "Duplex": 0.82, "2fmCon": 0.78}
        code_key  = list(bldg_labels.values())[bldg_code] if isinstance(bldg_code, int) else "1Fam"
        price = (80000 + lot * 3.2 + cond * 8500 + garage * 60 + bath * 12000
                 + bed * 5000 + kitchen_code * 9000 + bsmt_code * 7000)
        return price * bldg_mult.get(code_key, 1.0)

# ────────────────────────────────────────────────────────────────────────────────
# Session state initialisation
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.username = None
    st.session_state.user_id = None
if "saved_houses" not in st.session_state:
    st.session_state.saved_houses = []
if "registered_users" not in st.session_state:
    st.session_state.registered_users = []
if "current_page" not in st.session_state:
    st.session_state.current_page = "Predictor"
# FIX 4: Session-state message bus — lets sidebar actions post toasts across reruns
if "_toast_msg" not in st.session_state:
    st.session_state._toast_msg = None

def _flush_toast():
    """Call once per run to display any pending sidebar-action toast."""
    if st.session_state._toast_msg:
        st.toast(st.session_state._toast_msg)
        st.session_state._toast_msg = None

def load_user_data():
    if st.session_state.logged_in and st.session_state.user_id and db_available:
        st.session_state.saved_houses = load_user_houses(st.session_state.user_id)

# ────────────────────────────────────────────────────────────────────────────────
# Pages
def page_login():
    st.title("Login")
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login")
        if submitted:
            if db_available:
                user, err = login_user(username, password)
                if user:
                    st.session_state.logged_in = True
                    st.session_state.username = user['username']
                    st.session_state.user_id = user['id']
                    st.session_state._toast_msg = "✅ Login successful!"
                    load_user_data()
                    st.rerun()
                else:
                    st.error(err)
            else:
                # Fallback: hardcoded + session-registered users
                reg_users = {u["username"]: u["password"] for u in st.session_state.registered_users}
                all_users = {**HARDCODED_USERS, **reg_users}
                if username in all_users and all_users[username] == password:
                    st.session_state.logged_in = True
                    st.session_state.username = username
                    st.session_state.user_id = None
                    st.session_state._toast_msg = "✅ Login successful!"
                    st.rerun()
                else:
                    st.error("Invalid username or password")
    st.markdown("No account? **Register** or just use the app without logging in.")


def page_register():
    st.title("Register")
    with st.form("register_form"):
        name     = st.text_input("Full Name")
        email    = st.text_input("Email")
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        confirm  = st.text_input("Confirm Password", type="password")
        submitted = st.form_submit_button("Register")
        if submitted:
            if not (name and email and username and password):
                st.error("All fields required")
            elif password != confirm:
                st.error("Passwords do not match")
            elif db_available:
                success, message = register_user(username, password, name, email)
                if success:
                    st.success(message)
                    st.balloons()
                else:
                    st.error(message)
            else:
                existing = [u["username"] for u in st.session_state.registered_users]
                if username in HARDCODED_USERS or username in existing:
                    st.error("Username taken")
                else:
                    st.session_state.registered_users.append(
                        {"name": name, "email": email, "username": username, "password": password}
                    )
                    st.success("Registration successful! You can now login.")
                    st.balloons()


def page_predictor():
    st.header("House Price Predictor")
    st.divider()

    left, right = st.columns([1.6, 1], gap="large")

    with left:
        st.markdown('<div class="section-title">Property details</div>', unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        with c1:
            lot_area      = st.number_input("House Area (sq ft)", min_value=1300, max_value=50000, value=10000, step=100)
            full_bath     = st.slider("Number Of Bathrooms", 0, 4, 2)
            overall_cond  = st.slider("Overall House Condition (1–10)", 1, 10, 5)
        with c2:
            garage_area    = st.number_input("Garage Area (sq ft)", min_value=0, max_value=1488, value=400, step=10)
            bedroom_abv_gr = st.slider("Number Of Bedrooms", 0, 8, 3)

        st.markdown('<div class="section-title">Quality ratings</div>', unsafe_allow_html=True)
        q1, q2 = st.columns(2)
        with q1:
            kitchen_qual = st.select_slider("Kitchen Quality", options=list(kitchen_map.keys()), value="Average")
        with q2:
            bsmt_qual = st.select_slider("Basement Quality", options=list(bsmt_map.keys()), value="Average")

        st.markdown('<div class="section-title">Building type</div>', unsafe_allow_html=True)
        bldg_label = st.selectbox("Type of House", list(bldg_labels.keys()))

    kitchen_code = kitchen_map[kitchen_qual]
    bsmt_code    = bsmt_map[bsmt_qual]
    bldg_key     = bldg_labels[bldg_label]
    bldg_code    = bldgtype_to_code.get(bldg_key, 0) if model_loaded else list(bldg_labels.values()).index(bldg_key)

    price    = predict_price(lot_area, overall_cond, garage_area, full_bath,
                             bedroom_abv_gr, kitchen_code, bsmt_code, bldg_code)
    price_lo = price * 0.91
    price_hi = price * 1.09

    with right:
        st.markdown(f"""
        <div class="price-banner">
            <div class="price-label">Estimated sale price</div>
            <div class="price-amount">${price:,.0f}</div>
            <div class="price-range">Range: ${price_lo:,.0f} – ${price_hi:,.0f}</div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown('<div class="section-title">Input summary</div>', unsafe_allow_html=True)
        summary = pd.DataFrame({
            "Feature": ["Lot Area", "Bedrooms", "Bathrooms", "Garage", "Condition",
                        "Kitchen", "Basement", "Building Type"],
            "Value":   [f"{lot_area:,} sq ft", bedroom_abv_gr, full_bath,
                        f"{garage_area} sq ft", f"{overall_cond}/10",
                        kitchen_qual, bsmt_qual, bldg_key],
        })
        st.dataframe(summary, use_container_width=True, hide_index=True)

        if st.button("💾 Save Details", use_container_width=True):
            new_entry = {
                "lot_area": lot_area, "overall_cond": overall_cond, "garage_area": garage_area,
                "full_bath": full_bath, "bedroom_abv_gr": bedroom_abv_gr,
                "kitchen_qual": kitchen_qual, "bsmt_qual": bsmt_qual,
                "bldg_label": bldg_label, "bldg_key": bldg_key,
                "price": price, "price_lo": price_lo, "price_hi": price_hi,
            }
            if st.session_state.logged_in and db_available:
                if save_house_to_db(st.session_state.user_id, new_entry):
                    st.success("Saved successfully to database!")
                    load_user_data()
                else:
                    st.error("Failed to save to database.")
            else:
                st.session_state.saved_houses.append(new_entry)
                st.success("Saved in session (login to persist to database)!")


def page_summary():
    st.title("Summary")
    if not st.session_state.saved_houses:
        st.info("No saved houses yet. Go to Predictor and save some data.")
        return

    df = pd.DataFrame(st.session_state.saved_houses)

    # FIX 5: Guard display_cols — only keep columns that actually exist in the DataFrame.
    all_display_cols = ["bldg_key", "lot_area", "bedroom_abv_gr", "full_bath",
                        "garage_area", "overall_cond", "kitchen_qual", "bsmt_qual", "price"]
    display_cols = [c for c in all_display_cols if c in df.columns]
    st.dataframe(df[display_cols], use_container_width=True)

    col_left, col_right = st.columns(2, gap="large")

    with col_left:
        st.subheader("Feature Comparison Across Saved Houses")
        features = [f for f in ["lot_area", "garage_area", "bedroom_abv_gr", "full_bath"] if f in df.columns]
        fig, ax = plt.subplots(figsize=(8, 5))
        df[features].plot(kind="bar", ax=ax, width=0.8)
        ax.set_title("Saved Houses Features")
        ax.set_xlabel("House Index")
        ax.set_ylabel("Value")
        st.pyplot(fig)

    with col_right:
        st.subheader("Detailed View")
        idx = st.selectbox(
            "Choose a saved house",
            range(len(st.session_state.saved_houses)),
            format_func=lambda i: f"House {i+1} - ${float(st.session_state.saved_houses[i]['price']):,.0f}"
        )
        selected = st.session_state.saved_houses[idx]

        cond = int(selected["overall_cond"])
        fig_gauge = go.Figure(go.Indicator(
            mode="gauge+number", value=cond,
            title={'text': "Overall Condition (1-10)"},
            domain={'x': [0, 1], 'y': [0, 1]},
            gauge={
                'axis': {'range': [1, 10]},
                'bar': {'color': "#4CAF50"},
                'steps': [
                    {'range': [1, 4], 'color': "#ffcccc"},
                    {'range': [4, 7], 'color': "#ffffcc"},
                    {'range': [7, 10], 'color': "#ccffcc"},
                ],
                'threshold': {'line': {'color': "red", 'width': 4}, 'thickness': 0.75, 'value': cond}
            }
        ))
        fig_gauge.update_layout(height=250)
        st.plotly_chart(fig_gauge, use_container_width=True)

    st.markdown("---")
    st.subheader("House Price Range")

    # FIX 2 (applied at display too): guarantee float for Plotly — Decimal breaks JSON serialisation
    price_lo  = float(selected["price_lo"])
    price_mid = float(selected["price"])
    price_hi  = float(selected["price_hi"])

    fig_price = go.Figure()
    fig_price.add_trace(go.Bar(
        x=["Low", "Predicted", "High"],
        y=[price_lo, price_mid, price_hi],
        marker_color=["#ff9999", "#4CAF50", "#66b3ff"],
        text=[f"${price_lo:,.0f}", f"${price_mid:,.0f}", f"${price_hi:,.0f}"],
        textposition="auto"
    ))
    fig_price.update_layout(
        title="Price Range",
        yaxis_title="Price ($)",
        height=350,
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
        font=dict(color="white")
    )
    st.plotly_chart(fig_price, use_container_width=True)


def page_compare():
    st.title("Compare Houses")

    # FIX 6: house_inputs no longer accepts/uses a column parameter.
    # Caller wraps it in `with colX:` — passing the column object AND using
    # `with container:` inside caused double-nesting / duplicated widgets.
    def house_inputs(prefix, default_values=None):
        lot = st.number_input(
            f"{prefix} Lot Area (sq ft)", min_value=1300, max_value=50000,
            value=default_values.get("lot_area", 10000) if default_values else 10000,
            step=100, key=f"{prefix}_lot")
        garage = st.number_input(
            f"{prefix} Garage Area (sq ft)", min_value=0, max_value=1488,
            value=default_values.get("garage_area", 400) if default_values else 400,
            step=10, key=f"{prefix}_garage")
        full_bath = st.slider(
            f"{prefix} Bathrooms", 0, 4,
            value=default_values.get("full_bath", 2) if default_values else 2,
            key=f"{prefix}_bath")
        bed = st.slider(
            f"{prefix} Bedrooms", 0, 8,
            value=default_values.get("bedroom_abv_gr", 3) if default_values else 3,
            key=f"{prefix}_bed")
        cond = st.slider(
            f"{prefix} Condition (1-10)", 1, 10,
            value=default_values.get("overall_cond", 5) if default_values else 5,
            key=f"{prefix}_cond")
        kitchen = st.select_slider(
            f"{prefix} Kitchen Quality", options=list(kitchen_map.keys()),
            value=default_values.get("kitchen_qual", "Average") if default_values else "Average",
            key=f"{prefix}_kitchen")
        bsmt = st.select_slider(
            f"{prefix} Basement Quality", options=list(bsmt_map.keys()),
            value=default_values.get("bsmt_qual", "Average") if default_values else "Average",
            key=f"{prefix}_bsmt")

        bldg_keys  = list(bldg_labels.keys())
        default_bldg_idx = 0
        if default_values and "bldg_label" in default_values:
            try:
                default_bldg_idx = bldg_keys.index(default_values["bldg_label"])
            except ValueError:
                default_bldg_idx = 0
        bldg = st.selectbox(
            f"{prefix} Building Type", bldg_keys,
            index=default_bldg_idx, key=f"{prefix}_bldg")

        return {
            "lot_area": lot, "garage_area": garage, "full_bath": full_bath,
            "bedroom_abv_gr": bed, "overall_cond": cond,
            "kitchen_qual": kitchen, "bsmt_qual": bsmt, "bldg_label": bldg
        }

    if st.session_state.saved_houses:
        saved_options = {
            f"House {i+1} (${float(h['price']):,.0f})": h
            for i, h in enumerate(st.session_state.saved_houses)
        }
        chosen = st.selectbox("Load saved house as House A", options=list(saved_options.keys()), key="load_saved")
        if st.button("📂 Use Saved House as House A"):
            st.session_state["load_house_A"] = saved_options[chosen]
            st.rerun()
    else:
        st.info("No saved houses yet. Save some from Predictor page to load here.")

    colA, colB = st.columns(2, gap="large")
    default_A = st.session_state.get("load_house_A", None)

    with colA:
        st.subheader("House A Details")
        inputs_A = house_inputs("A", default_A)        # FIX 6: no column= arg

    with colB:
        st.subheader("House B Details")
        inputs_B = house_inputs("B", None)             # FIX 6: no column= arg

    def compute_price(inputs):
        kitchen_code = kitchen_map[inputs["kitchen_qual"]]
        bsmt_code    = bsmt_map[inputs["bsmt_qual"]]
        bldg_key_val = bldg_labels[inputs["bldg_label"]]
        bldg_code    = bldgtype_to_code.get(bldg_key_val, 0) if model_loaded else list(bldg_labels.values()).index(bldg_key_val)
        p = predict_price(inputs["lot_area"], inputs["overall_cond"], inputs["garage_area"],
                          inputs["full_bath"], inputs["bedroom_abv_gr"],
                          kitchen_code, bsmt_code, bldg_code)
        return float(p), bldg_key_val

    price_A, type_A = compute_price(inputs_A)
    price_B, type_B = compute_price(inputs_B)

    st.divider()
    st.subheader("Comparison Results")
    res_col1, res_col2 = st.columns(2)
    with res_col1:
        st.markdown(f"**House A Price:** ${price_A:,.0f}")
    with res_col2:
        st.markdown(f"**House B Price:** ${price_B:,.0f}")

    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        st.markdown("#### Price Comparison")
        fig_price = go.Figure()
        fig_price.add_trace(go.Bar(
            x=["House A", "House B"], y=[price_A, price_B],
            text=[f"${price_A:,.0f}", f"${price_B:,.0f}"], textposition="auto"
        ))
        fig_price.update_layout(yaxis_title="Price ($)", height=400)
        st.plotly_chart(fig_price, use_container_width=True)

    with chart_col2:
        st.markdown("#### Feature Comparison")
        numeric_features = ["Lot Area", "Garage Area", "Bedrooms", "Bathrooms"]
        values_A = [inputs_A["lot_area"], inputs_A["garage_area"], inputs_A["bedroom_abv_gr"], inputs_A["full_bath"]]
        values_B = [inputs_B["lot_area"], inputs_B["garage_area"], inputs_B["bedroom_abv_gr"], inputs_B["full_bath"]]
        df_feat = pd.DataFrame({"House A": values_A, "House B": values_B}, index=numeric_features)
        st.bar_chart(df_feat, height=400)

    diff_pct = ((price_B - price_A) / price_A) * 100 if price_A else 0
    st.metric("Price Difference (B vs A)", f"${price_B - price_A:,.0f}", f"{diff_pct:+.1f}%")

    with st.expander("See full side-by-side table"):
        comp_df = pd.DataFrame({
            "Feature": ["Lot Area", "Garage Area", "Bedrooms", "Bathrooms", "Condition",
                        "Kitchen", "Basement", "Building Type", "Predicted Price"],
            "House A": [f"{inputs_A['lot_area']} sq ft", f"{inputs_A['garage_area']} sq ft",
                        inputs_A['bedroom_abv_gr'], inputs_A['full_bath'],
                        f"{inputs_A['overall_cond']}/10", inputs_A['kitchen_qual'],
                        inputs_A['bsmt_qual'], type_A, f"${price_A:,.0f}"],
            "House B": [f"{inputs_B['lot_area']} sq ft", f"{inputs_B['garage_area']} sq ft",
                        inputs_B['bedroom_abv_gr'], inputs_B['full_bath'],
                        f"{inputs_B['overall_cond']}/10", inputs_B['kitchen_qual'],
                        inputs_B['bsmt_qual'], type_B, f"${price_B:,.0f}"]
        })
        st.dataframe(comp_df, use_container_width=True, hide_index=True)


# ────────────────────────────────────────────────────────────────────────────────
# Flush any pending toast from previous rerun (FIX 4)
_flush_toast()

# ────────────────────────────────────────────────────────────────────────────────
# Sidebar navigation
if st.session_state.logged_in:
    st.sidebar.subheader(f"Welcome, {st.session_state.username}")
else:
    st.sidebar.subheader("Welcome, Guest")

st.sidebar.markdown("---")

if st.sidebar.button("Home", use_container_width=True):
    st.session_state.current_page = "Predictor"
    st.rerun()

if st.sidebar.button("Summary", use_container_width=True):
    st.session_state.current_page = "Summary"
    st.rerun()

if st.sidebar.button("Compare", use_container_width=True):
    st.session_state.current_page = "Compare"
    st.rerun()

if st.sidebar.button("Login", use_container_width=True):
    st.session_state.current_page = "Login"
    st.rerun()

if st.sidebar.button("Register", use_container_width=True):
    st.session_state.current_page = "Register"
    st.rerun()

st.sidebar.markdown("---")

if st.session_state.logged_in:
    if st.sidebar.button("Log Out", use_container_width=True):
        st.session_state.logged_in = False
        st.session_state.username = None
        st.session_state.user_id = None
        st.session_state.saved_houses = []
        st.session_state._toast_msg = "👋 Logged out."
        st.rerun()

# FIX 4: Use toast (survives rerun) instead of st.success() which is wiped by rerun
if st.sidebar.button("🗑️ Reset saved data", use_container_width=True):
    if st.session_state.logged_in and db_available:
        if delete_all_user_houses(st.session_state.user_id):
            st.session_state._toast_msg = "🗑️ All saved houses cleared from database."
            load_user_data()
            st.rerun()
    else:
        st.session_state.saved_houses = []
        st.session_state._toast_msg = "🗑️ All saved houses cleared from session."
        st.rerun()

# ────────────────────────────────────────────────────────────────────────────────
# Page routing
page = st.session_state.current_page

if page == "Login":
    page_login()
elif page == "Register":
    page_register()
elif page == "Predictor":
    page_predictor()
elif page == "Summary":
    page_summary()
elif page == "Compare":
    page_compare()
