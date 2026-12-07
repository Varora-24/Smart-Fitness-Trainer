"""Adult nutrition estimates with explicit validation and confirmed saves."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import logging
import math
import streamlit as st
import pandas as pd
import core.data.db as db
from core.utils.auth import require_login
from core.data.nutrition import (
    calculate_bmr, calculate_tdee, calculate_macros, ACTIVITY_MULTIPLIERS,
    GOAL_CALORIE_ADJUSTMENT, WEIGHT_RANGE, HEIGHT_RANGE, AGE_RANGE,
)
from core.utils.icons import ui_alert, get_icon_html

st.set_page_config(page_title="AI Fitness Trainer — Nutrition", layout="wide")
require_login()
st.markdown(f"<h1>{get_icon_html('feature_nutrition', size=36)} Nutrition & Macro Calculator</h1>", unsafe_allow_html=True)
st.caption("General calorie and macro estimates for adults aged 18–100 using the Mifflin–St Jeor equation.")
ui_alert("These formula estimates are not individual dietary or medical advice. This calculator does not cover children, pregnancy, lactation, or conditions requiring an individual diet. Its supported input and output ranges do not establish that a target is appropriate for you. Consult a registered dietitian or doctor for personal guidance.", type="warning")

user_id = st.session_state["user_id"]
try:
    user = db.get_user_profile(user_id) or {}
except Exception:
    logging.exception("Nutrition profile could not be loaded")
    ui_alert("Your saved profile could not be loaded. Retry later or enter your details below to calculate a new estimate.", type="warning")
    user = {}

def numeric_default(field, default, bounds, integer=False):
    value = user.get(field)
    if (isinstance(value, (float, int)) and not isinstance(value, bool)
            and math.isfinite(value) and bounds[0] <= value <= bounds[1]
            and (not integer or float(value).is_integer())):
        return int(value) if integer else float(value)
    return default


def choice_default(field, choices, fallback):
    value = user.get(field)
    return choices.index(value if value in choices else fallback)


def estimates(profile):
    bmr = calculate_bmr(profile["weight_kg"], profile["height_cm"], profile["age"], profile["sex"])
    tdee = calculate_tdee(bmr, profile["activity_level"])
    return bmr, tdee, calculate_macros(tdee, profile["fitness_goal"], profile["weight_kg"])


existing_targets = None
if user and user.get("weight_kg"):
    try:
        existing_targets = estimates(user)
    except (ValueError, KeyError, TypeError):
        ui_alert("Your saved profile does not support a calculation. Review the values and formula choice below before saving a new estimate.", type="info")

with st.form("profile_form"):
    left, middle, right = st.columns(3)
    with left:
        weight = st.number_input("Weight (kg)", min_value=WEIGHT_RANGE[0], max_value=WEIGHT_RANGE[1],
                                 value=numeric_default("weight_kg", 70.0, WEIGHT_RANGE), step=0.5)
        height = st.number_input("Height (cm)", min_value=HEIGHT_RANGE[0], max_value=HEIGHT_RANGE[1],
                                 value=numeric_default("height_cm", 170.0, HEIGHT_RANGE), step=0.5)
    with middle:
        age = st.number_input("Age", min_value=AGE_RANGE[0], max_value=AGE_RANGE[1],
                              value=numeric_default("age", 25, AGE_RANGE, integer=True))
        coefficients = ["not specified", "male", "female"]
        sex = st.selectbox("Sex coefficient for the formula", coefficients,
                           index=choice_default("sex", coefficients, "not specified"),
                           help="The equation defines male and female coefficients. We never assume one from another identity or an unspecified value.")
    with right:
        activities = list(ACTIVITY_MULTIPLIERS)
        goals = list(GOAL_CALORIE_ADJUSTMENT)
        activity = st.selectbox("Activity level", activities,
                                index=choice_default("activity_level", activities, "moderate"))
        goal = st.selectbox("Fitness goal", goals,
                            index=choice_default("fitness_goal", goals, "maintain"))
    submitted = st.form_submit_button("Calculate & Save Profile")

if submitted:
    profile = {"weight_kg": weight, "height_cm": height, "age": age, "sex": sex,
               "activity_level": activity, "fitness_goal": goal}
    try:
        current_targets = estimates(profile)
    except ValueError as exc:
        ui_alert(str(exc), type="warning")
        current_targets = None
        existing_targets = None
    if current_targets:
        existing_targets = current_targets
        try:
            if not db.update_user_profile(user_id, **profile):
                raise RuntimeError("Profile save was not confirmed")
            ui_alert("Profile saved.", type="success")
        except Exception:
            logging.exception("Nutrition profile save failed")
            ui_alert("These estimates were calculated, but your profile was not saved. Submit again to retry.", type="warning")

if existing_targets:
    bmr, tdee, macros = existing_targets
    st.subheader("Daily formula estimates")
    columns = st.columns(4)
    columns[0].metric("Calories", f"{macros['calories']} kcal")
    columns[1].metric("Protein", f"{macros['protein_g']:.1f} g")
    columns[2].metric("Carbs", f"{macros['carbs_g']:.1f} g")
    columns[3].metric("Fat", f"{macros['fat_g']:.1f} g")
    st.caption(f"BMR: {bmr:.0f} kcal/day · TDEE: {tdee:.0f} kcal/day. Targets outside 1200–6000 kcal/day or with an infeasible macro budget are unsupported.")
    st.bar_chart(pd.DataFrame({"Grams": [macros["protein_g"], macros["carbs_g"], macros["fat_g"]]},
                              index=["Protein", "Carbs", "Fat"]))
else:
    ui_alert("Fill in the profile and choose a formula coefficient to calculate an estimate.", type="info")
