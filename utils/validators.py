"""Checks shared by registration, password reset and settings."""
import re

EMAIL = r"[^@\s]+@[^@\s]+\.[^@\s]+"
MOBILE = r"[6-9][0-9]{9}"
PAN = r"[A-Z]{5}[0-9]{4}[A-Z]"
# state code, PAN, registration number, the letter Z, check character
GSTIN = r"(0[1-9]|[12][0-9]|3[0-8]|97|99)[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]"


def password_problem(password):
    """A message for the user, or None if the password is acceptable."""
    if len(password) < 6 or not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        return "Password needs 6 or more characters, with a letter and a number."
    if len(password.encode()) > 72:
        return "Password is too long. Use 72 characters or fewer."
    return None


def tax_id_problems(gst_status, gstin, pan):
    problems = []
    if gst_status in ("Registered", "Composition") and not gstin:
        problems.append("Please enter your GSTIN.")
    if gst_status == "Unregistered" and gstin:
        problems.append("Remove the GSTIN, or change the GST status to Registered.")
    if gstin and not re.fullmatch(GSTIN, gstin):
        problems.append("Enter a valid GSTIN, like 03ABCDE1234F1Z5.")
    if pan and not re.fullmatch(PAN, pan):
        problems.append("Enter a valid PAN, like ABCDE1234F.")
    elif pan and gstin and re.fullmatch(GSTIN, gstin) and gstin[2:12] != pan:
        problems.append("The PAN does not match the PAN inside the GSTIN (characters 3 to 12).")
    return problems