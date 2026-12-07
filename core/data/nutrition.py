"""Validated adult nutrition estimates; no UI, persistence, or medical claims."""

import math

WEIGHT_RANGE = (30.0, 300.0)
HEIGHT_RANGE = (100.0, 250.0)
AGE_RANGE = (18, 100)
# These are this calculator's supported output limits, not medical safety limits.
CALORIE_RANGE = (1200, 6000)

ACTIVITY_MULTIPLIERS = {
    "sedentary": 1.2, "light": 1.375, "moderate": 1.55,
    "active": 1.725, "very_active": 1.9,
}
GOAL_CALORIE_ADJUSTMENT = {"lose_fat": -500, "maintain": 0, "gain_muscle": 300}


def _number(value, name, lower, upper):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number.")
    if not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError(f"{name} must be between {lower:g} and {upper:g}.")
    return float(value)


def calculate_bmr(weight_kg: float, height_cm: float, age: int, sex: str) -> float:
    """Mifflin–St Jeor estimate for supported adult inputs.

    The equation has separate male/female coefficients. The caller must choose
    a coefficient explicitly; other values are never silently mapped to one.
    """
    weight = _number(weight_kg, "Weight (kg)", *WEIGHT_RANGE)
    height = _number(height_cm, "Height (cm)", *HEIGHT_RANGE)
    years = _number(age, "Age", *AGE_RANGE)
    if not years.is_integer():
        raise ValueError("Age must be a whole number of years.")
    if sex not in ("male", "female"):
        raise ValueError("Choose a male or female formula coefficient; this equation does not define another coefficient.")
    return 10 * weight + 6.25 * height - 5 * years + (5 if sex == "male" else -161)


def calculate_tdee(bmr: float, activity_level: str) -> float:
    """Apply a supported activity multiplier to a positive finite BMR."""
    basal = _number(bmr, "BMR", 1, 10_000)
    if activity_level not in ACTIVITY_MULTIPLIERS:
        raise ValueError("Choose a supported activity level.")
    return basal * ACTIVITY_MULTIPLIERS[activity_level]


def calculate_macros(tdee: float, goal: str, weight_kg: float) -> dict:
    """Return a feasible calorie/macro allocation or explain why unsupported.

    Protein uses the configured goal ratio and fat gets 25% of energy. We reject
    profiles for which these exceed the budget instead of clamping carbs and
    returning macros that do not add up. Gram values retain one decimal place.
    """
    expenditure = _number(tdee, "TDEE", 1, 20_000)
    weight = _number(weight_kg, "Weight (kg)", *WEIGHT_RANGE)
    if goal not in GOAL_CALORIE_ADJUSTMENT:
        raise ValueError("Choose a supported fitness goal.")
    calories = round(expenditure + GOAL_CALORIE_ADJUSTMENT[goal])
    if not CALORIE_RANGE[0] <= calories <= CALORIE_RANGE[1]:
        raise ValueError("This calculator supports adult estimates from 1200 to 6000 kcal/day. This profile and goal fall outside that range; request individual dietary guidance.")
    ratio = 2.2 if goal == "gain_muscle" else 2.0 if goal == "lose_fat" else 1.6
    protein = round(weight * ratio, 1)
    fat = round(calories * 0.25 / 9, 1)
    remaining = calories - protein * 4 - fat * 9
    if remaining < 0:
        raise ValueError("The configured protein and fat targets exceed this calorie budget. This calculator cannot provide a consistent plan for this profile and goal; request individual dietary guidance.")
    carbs = round(remaining / 4, 1)
    return {"calories": calories, "protein_g": protein, "carbs_g": carbs, "fat_g": fat}
