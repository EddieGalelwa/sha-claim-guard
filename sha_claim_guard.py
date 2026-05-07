"""
SHA Claim Guard - Main Streamlit Application
Production-ready claim validation system for Kenyan hospitals
Built with real SHA rules and official tariff data
"""

import streamlit as st
import sqlite3
import bcrypt
import json
import re
import os
import io
from datetime import datetime, timedelta, date
from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from PIL import Image
import numpy as np

# Try to import OCR libraries - handle gracefully if not available
# Patch PIL for EasyOCR compatibility with Pillow 10+
try:
    from PIL import Image
    if not hasattr(Image, 'ANTIALIAS'):
        Image.ANTIALIAS = Image.Resampling.LANCZOS
except:
    pass

try:
    import easyocr
    import cv2
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

try:
    from pdf2image import convert_from_path
    PDF_AVAILABLE = True
except ImportError:
    PDF_AVAILABLE = False

try:
    import PyPDF2
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False


# ============================================================
# SAFE DATA PARSING HELPER (handles both JSON and Python string formats)
# ============================================================
import ast

def safe_parse(data_str, default=None):
    """Safely parse database strings that may be JSON or Python literals"""
    if default is None:
        default = {}
    if not data_str or str(data_str).strip() == "" or str(data_str).strip() == "None":
        return default
    try:
        return json.loads(data_str)
    except (json.JSONDecodeError, TypeError):
        try:
            # Handle Python-style strings with single quotes
            return ast.literal_eval(data_str)
        except (ValueError, SyntaxError, TypeError):
            return default

# ============================================================
# CONFIGURATION
# ============================================================
DB_PATH = "sha_claims.db"
ADMIN_PASSWORD = "eddie2026"

# Page configuration
st.set_page_config(
    page_title="SHA Claim Guard",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ============================================================
# DATABASE CONNECTION HELPERS
# ============================================================
def get_db_connection():
    """Get a database connection with row factory"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def log_action(action, hospital_name=None, details=None):
    """Log system actions for audit trail"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO system_logs (action, hospital_name, details) VALUES (?, ?, ?)",
            (action, hospital_name, details)
        )
        conn.commit()
        conn.close()
    except:
        pass


# ============================================================
# DATABASE MIGRATION / NEW TABLES
# ============================================================
def ensure_new_tables():
    """Create new tables for form builder and feedback (idempotent)"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Form templates table - each hospital designs their own claim form layout
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS form_templates (
            template_id INTEGER PRIMARY KEY AUTOINCREMENT,
            hospital_name TEXT NOT NULL,
            template_name TEXT NOT NULL DEFAULT 'Default',
            template_config TEXT NOT NULL,  -- JSON: fields, order, required, labels
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(hospital_name, template_name)
        )
    """)

    # Feedback table - user feedback on system performance
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
            hospital_name TEXT,
            user_name TEXT,
            category TEXT NOT NULL CHECK(category IN ('bug', 'feature_request', 'improvement', 'praise', 'other')),
            severity TEXT NOT NULL CHECK(severity IN ('low', 'medium', 'high', 'critical')),
            page_or_feature TEXT,
            message TEXT NOT NULL,
            status TEXT DEFAULT 'new' CHECK(status IN ('new', 'acknowledged', 'in_progress', 'resolved', 'closed')),
            admin_reply TEXT,
            admin_replied_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Add custom_fields column to claims if not exists
    try:
        cursor.execute("ALTER TABLE claims ADD COLUMN custom_fields TEXT")
    except sqlite3.OperationalError:
        pass

    # Add service_type column to claims if not exists
    try:
        cursor.execute("ALTER TABLE claims ADD COLUMN service_type TEXT")
    except sqlite3.OperationalError:
        pass

    conn.commit()
    conn.close()

# Run migration on startup
ensure_new_tables()

# ============================================================
# AUTHENTICATION
# ============================================================
def hash_password(password):
    """Hash a password using bcrypt"""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password, hashed):
    """Verify a password against its hash"""
    return bcrypt.checkpw(password.encode(), hashed.encode())

def authenticate_user(hospital_name, password):
    """Authenticate a hospital user"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT * FROM hospitals WHERE hospital_name = ? AND status = 'active'",
        (hospital_name,)
    )
    user = cursor.fetchone()
    conn.close()
    if user and verify_password(password, user["password_hash"]):
        return dict(user)
    return None

def is_admin(hospital_name):
    """Check if user is admin"""
    return hospital_name == "ADMIN"

# ============================================================
# SESSION STATE MANAGEMENT
# ============================================================
def init_session_state():
    """Initialize all session state variables"""
    defaults = {
        "authenticated": False,
        "user": None,
        "is_admin": False,
        "current_page": "dashboard",
        "claim_data": {},
        "ocr_results": {},
        "validation_results": {},
        "rejection_score": 100,
        "refresh_trigger": 0,
        "form_key": 0,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

init_session_state()

# ============================================================
# UI STYLING
# ============================================================
def apply_custom_css():
    st.markdown("""
    <style>
        .main-header { font-size: 2.5rem; font-weight: bold; color: #1a5276; text-align: center; margin-bottom: 0.5rem; }
        .sub-header { font-size: 1.2rem; color: #5d6d7e; text-align: center; margin-bottom: 2rem; }
        .score-green { background-color: #d5f4e6; border-left: 5px solid #27ae60; padding: 1rem; border-radius: 5px; }
        .score-yellow { background-color: #fef9e7; border-left: 5px solid #f39c12; padding: 1rem; border-radius: 5px; }
        .score-red { background-color: #fadbd8; border-left: 5px solid #e74c3c; padding: 1rem; border-radius: 5px; }
        .error-item { background-color: #fff3cd; border-left: 4px solid #ffc107; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
        .critical-error { background-color: #f8d7da; border-left: 4px solid #dc3545; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
        .success-item { background-color: #d1edff; border-left: 4px solid #17a2b8; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
        .claim-report { font-family: 'Segoe UI', Arial, sans-serif; max-width: 800px; margin: 0 auto; background: white; padding: 40px; border: 1px solid #ddd; }
        .report-header { text-align: center; border-bottom: 3px solid #1a5276; padding-bottom: 20px; margin-bottom: 30px; }
        .report-section { margin: 20px 0; }
        .report-table { width: 100%; border-collapse: collapse; margin: 15px 0; }
        .report-table th { background: #1a5276; color: white; padding: 10px; text-align: left; }
        .report-table td { padding: 10px; border-bottom: 1px solid #ddd; }
        .report-footer { margin-top: 40px; padding-top: 20px; border-top: 2px solid #1a5276; font-size: 0.9rem; color: #666; }
        .stamp { display: inline-block; padding: 8px 20px; border: 3px solid; border-radius: 5px; font-weight: bold; font-size: 1.2rem; margin: 10px 0; }
        .stamp-approved { border-color: #27ae60; color: #27ae60; }
        .stamp-rejected { border-color: #e74c3c; color: #e74c3c; }
        .stamp-pending { border-color: #f39c12; color: #f39c12; }
    </style>
    """, unsafe_allow_html=True)

apply_custom_css()

# ============================================================
# VALIDATION ENGINE
# ============================================================
class ClaimValidator:
    """Core validation engine for SHA claims using real published rules"""

    def __init__(self):
        self.errors = []
        self.warnings = []
        self.score = 100
        self.conn = get_db_connection()

    def validate_patient_id(self, patient_id):
        """Rule 1: Patient ID must be exactly 8 digits, numeric only"""
        if not patient_id:
            self.errors.append({"field": "Patient ID", "message": "Patient ID is required - Enter the 8-digit national ID number", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if not re.match(r"^\d{8}$", str(patient_id).strip()):
            self.errors.append({"field": "Patient ID", "message": f"Invalid format: {patient_id} - Must be exactly 8 digits (e.g., 12345678)", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        return True

    def validate_patient_name(self, name):
        """Patient name must not be empty"""
        if not name or not str(name).strip():
            self.errors.append({"field": "Patient Name", "message": "Patient name is required - Enter full name as on ID", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        return True

    def validate_patient_phone(self, phone):
        """Patient phone must be valid Kenyan format"""
        if not phone or not str(phone).strip():
            self.warnings.append({"field": "Patient Phone", "message": "Patient phone number is recommended for follow-up contact", "severity": "warning", "points": 3})
            self.score -= 3
            return False
        phone_clean = re.sub(r"[^\d]", "", str(phone).strip())
        if not re.match(r"^(2547[0-9]{8}|07[0-9]{8}|\+2547[0-9]{8})$", phone_clean):
            self.warnings.append({"field": "Patient Phone", "message": f"Phone format may be invalid: {phone} - Use format 07XXXXXXXX or 2547XXXXXXXX", "severity": "warning", "points": 3})
            self.score -= 3
            return False
        return True

    def validate_service_date(self, service_date):
        """Rule 2: Service date cannot be future, cannot be more than 30 days past"""
        if not service_date:
            self.errors.append({"field": "Service Date", "message": "Service date is required", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        today = date.today()
        if isinstance(service_date, str):
            try:
                service_date = datetime.strptime(service_date, "%Y-%m-%d").date()
            except:
                try:
                    service_date = datetime.strptime(service_date, "%d/%m/%Y").date()
                except:
                    self.errors.append({"field": "Service Date", "message": f"Invalid date format: {service_date} - Use YYYY-MM-DD or DD/MM/YYYY", "severity": "critical", "points": 20})
                    self.score -= 20
                    return False
        if service_date > today:
            self.errors.append({"field": "Service Date", "message": f"Future date not allowed: {service_date} - Service date cannot be after today ({today})", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if (today - service_date).days > 30:
            self.errors.append({"field": "Service Date", "message": f"Claim too old: {service_date} - Must be submitted within 30 days (today is {today})", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        return True

    def validate_facility_code(self, facility_code):
        """Rule 4: Facility code must match registered format"""
        if not facility_code:
            self.errors.append({"field": "Facility Code", "message": "Facility code is required - Enter SHA-registered facility code", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if len(str(facility_code).strip()) < 4:
            self.errors.append({"field": "Facility Code", "message": f"Facility code too short: {facility_code} - Minimum 4 characters required", "severity": "warning", "points": 5})
            self.score -= 5
            return False
        return True

    def validate_doctor(self, doctor_name, kmpdb_number):
        """Rule 4: Doctor name and KMPDB number validation"""
        if not doctor_name or not str(doctor_name).strip():
            self.errors.append({"field": "Doctor Name", "message": "Attending doctor name is required - Enter doctor full name", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if not kmpdb_number:
            self.errors.append({"field": "Doctor KMPDB", "message": "Doctor KMPDB number is required - Enter 6-digit Kenya Medical Practitioners and Dentists Board number", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if not re.match(r"^\d{6}$", str(kmpdb_number).strip()):
            self.errors.append({"field": "Doctor KMPDB", "message": f"Invalid KMPDB: {kmpdb_number} - Must be exactly 6 digits", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        return True

    def validate_service_codes(self, service_codes):
        """Rule 6 and 7: Service code must exist in SHA tariff database"""
        if not service_codes:
            self.errors.append({"field": "Service Codes", "message": "At least one service code is required - Select from SHA tariff list", "severity": "critical", "points": 20})
            self.score -= 20
            return []
        valid_codes = []
        cursor = self.conn.cursor()
        for code in service_codes:
            code = str(code).strip().upper()
            cursor.execute("SELECT * FROM sha_tariff WHERE service_code = ?", (code,))
            result = cursor.fetchone()
            if not result:
                self.errors.append({"field": "Service Code", "message": f"Invalid code: {code} - Not found in SHA tariff database. Check spelling or update tariff.", "severity": "critical", "points": 10})
                self.score -= 10
            else:
                valid_codes.append(dict(result))
        return valid_codes

    def validate_diagnosis_code(self, diagnosis_code):
        """Rule 5: ICD-10 code must match pattern: letter + 2 digits + optional .digit"""
        if not diagnosis_code:
            self.errors.append({"field": "Diagnosis Code", "message": "ICD-10 diagnosis code is required - Enter valid ICD-10 code (e.g., B50.9)", "severity": "critical", "points": 20})
            self.score -= 20
            return None
        diagnosis_code = str(diagnosis_code).strip().upper()
        if not re.match(r"^[A-Z]\d{2}(\.\d+)?$", diagnosis_code):
            self.errors.append({"field": "Diagnosis Code", "message": f"Invalid ICD-10 format: {diagnosis_code} - Must be letter + 2 digits + optional decimal (e.g., B50.9, J06.9)", "severity": "critical", "points": 10})
            self.score -= 10
            return None
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM icd10_codes WHERE code = ?", (diagnosis_code,))
        result = cursor.fetchone()
        if not result:
            self.warnings.append({"field": "Diagnosis Code", "message": f"Code not in database: {diagnosis_code} - Verify code is correct or add to ICD-10 directory", "severity": "warning", "points": 5})
            self.score -= 5
        return dict(result) if result else None

    def validate_billed_amount(self, amount, service_codes_data, diagnosis_data, expected_total=0, service_quantities=None):
        """Rule 3: Billed amount must be positive, compared against expected total from quantities"""
        if not amount:
            self.errors.append({"field": "Billed Amount", "message": "Billed amount is required - Enter total amount billed for services", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        try:
            amount = float(amount)
        except:
            self.errors.append({"field": "Billed Amount", "message": f"Invalid amount: {amount} - Must be a valid number", "severity": "critical", "points": 20})
            self.score -= 20
            return False
        if amount <= 0:
            self.errors.append({"field": "Billed Amount", "message": f"Amount must be positive: KES {amount} - Enter amount greater than zero", "severity": "critical", "points": 20})
            self.score -= 20
            return False

        # New logic: compare against expected total from quantities
        if expected_total > 0:
            variance_pct = ((amount - expected_total) / expected_total) * 100 if expected_total > 0 else 0
            if amount > expected_total * 1.15:
                self.errors.append({"field": "Billed Amount", "message": f"Over-billing detected: KES {amount:,.2f} vs Expected KES {expected_total:,.2f} (+{variance_pct:.1f}%) - Check quantities or provide justification", "severity": "warning", "points": 10})
                self.score -= 10
            elif amount < expected_total * 0.5:
                self.warnings.append({"field": "Billed Amount", "message": f"Possible under-billing: KES {amount:,.2f} vs Expected KES {expected_total:,.2f} ({variance_pct:.1f}%) - Verify all services and quantities included", "severity": "warning", "points": 5})
                self.score -= 5
            else:
                self.warnings.append({"field": "Billed Amount", "message": f"Amount within range: KES {amount:,.2f} vs Expected KES {expected_total:,.2f} ({variance_pct:+.1f}%)", "severity": "success", "points": 0})
        else:
            # Fallback to old logic if no expected total
            total_limit = 0
            for svc in service_codes_data:
                limit = svc.get("outpatient_limit") or svc.get("inpatient_limit") or 0
                total_limit += limit
            if total_limit > 0 and amount > total_limit * 1.1:
                self.errors.append({"field": "Billed Amount", "message": f"Over-billing detected: KES {amount:.2f} vs SHA limit KES {total_limit:.2f} - Reduce amount or provide justification", "severity": "warning", "points": 10})
                self.score -= 10
            elif total_limit > 0 and amount < total_limit * 0.5:
                self.warnings.append({"field": "Billed Amount", "message": f"Possible under-billing: KES {amount:.2f} vs SHA limit KES {total_limit:.2f} - Verify all services included", "severity": "warning", "points": 5})
                self.score -= 5
        return True

    def validate_signatures(self, patient_signed, doctor_signed):
        """Rule 8: Signatures must be indicated as signed"""
        if not patient_signed:
            self.errors.append({"field": "Patient Signature", "message": "Patient signature/consent is required - Obtain patient signature or mark as signed", "severity": "critical", "points": 15})
            self.score -= 15
        if not doctor_signed:
            self.errors.append({"field": "Doctor Signature", "message": "Doctor signature is required - Attending doctor must sign claim form", "severity": "critical", "points": 15})
            self.score -= 15

    def validate_documents(self, documents_present, service_type):
        """Rule 8: All required documents must be listed as present"""
        if not documents_present:
            self.errors.append({"field": "Documents", "message": "Document checklist is required - Mark all required documents as present", "severity": "critical", "points": 10})
            self.score -= 10
            return
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT required_documents FROM document_templates WHERE service_type = ? AND (hospital_name = 'SYSTEM' OR hospital_name = ?)",
            (service_type, st.session_state.get("user", {}).get("hospital_name", ""))
        )
        result = cursor.fetchone()
        if result:
            required = safe_parse(result["required_documents"], [])
            missing = [doc for doc in required if not documents_present.get(doc, False)]
            for doc in missing:
                self.errors.append({"field": "Documents", "message": f"Missing document: {doc} - Attach {doc} before submission", "severity": "warning", "points": 10})
                self.score -= 10

    def check_duplicate(self, patient_id, service_date, service_codes, hospital_name):
        """Rule 10: Claim cannot be duplicate"""
        cursor = self.conn.cursor()
        if isinstance(service_date, date):
            service_date = service_date.strftime("%Y-%m-%d")
        cursor.execute("SELECT * FROM claims WHERE patient_id = ? AND service_date = ? AND hospital_name = ?", (patient_id, service_date, hospital_name))
        existing = cursor.fetchone()
        if existing:
            existing_codes = safe_parse(existing["service_codes"], [])
            if set(existing_codes) == set(service_codes):
                self.errors.append({"field": "Duplicate", "message": f"Duplicate claim detected: Same patient, date, and services already submitted (Claim ID: {existing['claim_id']})", "severity": "critical", "points": 20})
                self.score -= 20
                return True
        return False

    def validate_code_diagnosis_match(self, service_codes_data, diagnosis_data):
        """Rule 7: Service code must match diagnosis category"""
        if not diagnosis_data or not service_codes_data:
            return
        diag_category = diagnosis_data.get("category", "").lower()
        maternity_codes = ["PROC-DELIVERY", "PROC-CS", "BED-MAT", "PROC-IUD"]
        surgery_codes = ["PROC-CS", "PROC-APPEND", "PROC-HERNIA", "PROC-TONSIL", "PROC-DNC"]
        for svc in service_codes_data:
            code = svc["service_code"]
            if diag_category == "maternity" and code in surgery_codes and code not in maternity_codes:
                self.warnings.append({"field": "Code Match", "message": f"Possible mismatch: {code} ({svc['description']}) with maternity diagnosis - Verify service is appropriate", "severity": "warning", "points": 5})
                self.score -= 5
            if diag_category != "maternity" and code in maternity_codes:
                self.warnings.append({"field": "Code Match", "message": f"Possible mismatch: {code} ({svc['description']}) requires maternity diagnosis - Verify or change code", "severity": "warning", "points": 5})
                self.score -= 5

    def get_score_color(self):
        if self.score >= 90:
            return "green"
        elif self.score >= 70:
            return "yellow"
        else:
            return "red"

    def get_score_status(self):
        if self.score >= 90:
            return "READY TO SUBMIT"
        elif self.score >= 70:
            return "MINOR FIXES NEEDED"
        else:
            return "MAJOR ERRORS - DO NOT SUBMIT"

    def close(self):
        self.conn.close()

# ============================================================
# OCR ENGINE - ALL METHODS INSIDE THE CLASS
# ============================================================
class OCREngine:
    """OCR text extraction from images and PDFs with intelligent parsing"""

    def __init__(self):
        self.reader = None
        if OCR_AVAILABLE:
            try:
                self.reader = easyocr.Reader(["en"], gpu=False)
            except Exception as e:
                st.warning(f"OCR initialization failed: {e}")

    def extract_from_image(self, image_bytes):
        """Extract text from image bytes with preprocessing"""
        if not OCR_AVAILABLE or not self.reader:
            return {"success": False, "error": "OCR not available - Install easyocr and opencv-python", "text": ""}
        try:
            image = Image.open(io.BytesIO(image_bytes))
            # Convert to RGB if necessary
            if image.mode != 'RGB':
                image = image.convert('RGB')
            # Resize if too small for better OCR
            min_dim = 800
            if min(image.size) < min_dim:
                ratio = min_dim / min(image.size)
                new_size = (int(image.size[0] * ratio), int(image.size[1] * ratio))
                image = image.resize(new_size, Image.Resampling.LANCZOS)
            image_array = np.array(image)
            results = self.reader.readtext(image_array, detail=1)
            text = "\n".join([r[1] for r in results])
            confidence = sum([r[2] for r in results]) / len(results) if results else 0
            return {"success": True, "text": text, "details": results, "confidence": round(confidence, 2), "method": "OCR"}
        except Exception as e:
            return {"success": False, "error": str(e), "text": ""}

    def extract_from_pdf(self, pdf_bytes):
        """Extract text from PDF bytes - tries multiple methods"""
        text = ""
        method_used = ""

        # Method 1: PyPDF2 text extraction (for text-based PDFs)
        if PYPDF_AVAILABLE:
            try:
                pdf_file = io.BytesIO(pdf_bytes)
                reader = PyPDF2.PdfReader(pdf_file)
                for page in reader.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"
                if text.strip():
                    method_used = "PyPDF2"
                    return {"success": True, "text": text.strip(), "method": method_used, "confidence": 0.95}
            except Exception as e:
                pass

        # Method 2: pdf2image + OCR (for scanned/image-based PDFs)
        if PDF_AVAILABLE and OCR_AVAILABLE and self.reader:
            try:
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                    tmp.write(pdf_bytes)
                    tmp_path = tmp.name

                images = convert_from_path(tmp_path, dpi=300)  # Higher DPI for better quality
                all_text = []
                all_confidences = []

                for i, img in enumerate(images):
                    # Convert PIL to numpy for EasyOCR
                    img_array = np.array(img)
                    results = self.reader.readtext(img_array, detail=1)
                    page_text = "\n".join([r[1] for r in results])
                    page_conf = sum([r[2] for r in results]) / len(results) if results else 0
                    all_text.append(page_text)
                    all_confidences.append(page_conf)

                os.unlink(tmp_path)

                full_text = "\n\n".join(all_text)
                avg_conf = sum(all_confidences) / len(all_confidences) if all_confidences else 0

                if full_text.strip():
                    method_used = "OCR"
                    return {"success": True, "text": full_text.strip(), "method": method_used, 
                            "confidence": round(avg_conf, 2), "pages": len(images)}
            except Exception as e:
                return {"success": False, "error": str(e), "text": text if text else "", "method": "failed"}

        # Fallback: no method worked
        if text.strip():
            return {"success": True, "text": text.strip(), "method": "partial", "confidence": 0.5}
        return {"success": False, "error": "No PDF extraction method available", "text": "", "method": "none"}

    def _clean_value(self, value):
        """Clean extracted values by removing common trailing artifacts"""
        if not value:
            return ""
        value = str(value).strip()
        # Remove common OCR noise
        value = re.sub(r'[^\w\s\d\.\-\+\/@]', '', value)
        trailing_patterns = [
            r'\s+(DOB|Gender|Age|Address|Phone|Email|ID|National|Date|Service|Visit|Facility|Code|Clinic|Doctor|Physician|Dr|Attending|KMPDB|Lic|License|Registration|MD|ICD-10|Diagnosis|DX|Amount|Total|KES|Bill|Fee|Signature|Consent).*$',
            r'\s+(Patient|Name|Full|Hospital|Clinic|Department|Ward|Room|Bed).*$',
        ]
        for pattern in trailing_patterns:
            value = re.sub(pattern, '', value, flags=re.IGNORECASE)
        return value.strip()

    def _extract_from_line_pairs(self, lines):
        """Extract field-value pairs where label and value are on same line separated by colon or tab"""
        data = {}
        field_mappings = {
            "patient_id": ["patient id", "id number", "national id", "id no", "id #", "patient no", "file no", "mrn", "id/national"],
            "patient_name": ["patient name", "name", "full name", "patient\'s name", "client name", "patient name(s)"],
            "patient_phone": ["phone", "mobile", "cell", "tel", "contact", "phone number", "mobile number", "telephone"],
            "service_date": ["date", "service date", "visit date", "consultation date", "admission date", "discharge date", "date of service"],
            "facility_code": ["facility", "facility code", "clinic code", "hospital code", "branch code", "facility no"],
            "doctor": ["doctor", "physician", "attending", "attending doctor", "consultant", "practitioner", "medical officer", "m.o"],
            "kmpdb": ["kmpdb", "lic no", "license no", "license number", "reg no", "registration no", "md lic", "practicing no"],
            "diagnosis": ["diagnosis", "primary diagnosis", "dx", "icd-10", "icd10", "diagnostic code", "final diagnosis"],
            "amount": ["amount", "total", "total amount", "bill", "billed amount", "fee", "charges", "cost", "total cost", "grand total"],
        }
        for line in lines:
            line_lower = line.lower().strip()
            if ':' in line:
                parts = line.split(':', 1)
                if len(parts) == 2:
                    label = parts[0].strip().lower()
                    value = parts[1].strip()
                    for field_key, aliases in field_mappings.items():
                        if any(alias in label for alias in aliases):
                            cleaned = self._clean_value(value)
                            if cleaned and len(cleaned) > 1:
                                data[field_key] = cleaned
                                break
            elif '  ' in line or '\t' in line:
                parts = re.split(r'\s{2,}|\t', line)
                if len(parts) >= 2:
                    label = parts[0].strip().lower()
                    value = parts[-1].strip()
                    for field_key, aliases in field_mappings.items():
                        if any(alias in label for alias in aliases):
                            cleaned = self._clean_value(value)
                            if cleaned and len(cleaned) > 1:
                                data[field_key] = cleaned
                                break
        return data

    def _extract_from_adjacent_lines(self, lines):
        """Extract where label is on one line and value on next"""
        data = {}
        field_mappings = {
            "patient_id": ["patient id", "id number", "national id", "id no", "patient no", "mrn"],
            "patient_name": ["patient name", "name", "full name", "patient\'s name"],
            "patient_phone": ["phone", "mobile", "cell", "tel", "contact number", "telephone"],
            "service_date": ["date", "service date", "visit date", "date of service"],
            "facility_code": ["facility", "facility code", "clinic", "hospital code"],
            "doctor": ["doctor", "physician", "attending", "consultant", "medical officer"],
            "kmpdb": ["kmpdb", "license no", "reg no", "md lic", "practicing no"],
            "diagnosis": ["diagnosis", "dx", "icd-10", "icd10", "final diagnosis"],
            "amount": ["amount", "total", "bill", "fee", "charges", "grand total"],
        }
        for i, line in enumerate(lines):
            line_lower = line.lower().strip()
            for field_key, aliases in field_mappings.items():
                if any(alias in line_lower for alias in aliases):
                    if i + 1 < len(lines):
                        next_line = lines[i + 1].strip()
                        is_label = any(a in next_line.lower() for a in ["id", "name", "date", "code", "doctor", "diagnosis", "amount", "phone"])
                        if next_line and not is_label and len(next_line) > 1:
                            cleaned = self._clean_value(next_line)
                            if cleaned and len(cleaned) > 1:
                                data[field_key] = cleaned
                                break
        return data

    def _detect_service_codes_in_text(self, text, lines):
        """Auto-detect SHA service codes mentioned in the document"""
        detected_codes = []
        # Pattern for standard SHA codes
        code_patterns = [
            r'\b(CONSULT-[A-Z]+)\b',
            r'\b(LAB-[A-Z]+)\b',
            r'\b(PROC-[A-Z]+)\b',
            r'\b(BED-[A-Z]+)\b',
            r'\b(IMG-[A-Z-]+)\b',
            r'\b(PHARM-[A-Z]+)\b',
            r'\b(DENTAL-[A-Z]+)\b',
            r'\b(MAT-[A-Z-]+)\b',
            r'\b(SURG-[A-Z]+)\b',
            r'\b(THEAT-[A-Z]+)\b',
            r'\b(ANAEST-[A-Z]+)\b',
        ]
        for pattern in code_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            detected_codes.extend([m.upper() for m in matches])
        # Also look for codes at start of lines
        for line in lines:
            match = re.match(r'^([A-Z]{2,}-[A-Z0-9-]+)\s+', line)
            if match:
                code = match.group(1).upper()
                if code not in detected_codes:
                    detected_codes.append(code)
        return list(set(detected_codes))

    def _detect_sections(self, text, lines):
        """Detect document sections and what's filled vs missing"""
        sections = {
            "patient_info": {"found": False, "fields": []},
            "diagnosis": {"found": False, "fields": []},
            "services": {"found": False, "fields": []},
            "billing": {"found": False, "fields": []},
            "signatures": {"found": False, "fields": []},
            "documents": {"found": False, "fields": []},
        }
        text_lower = text.lower()
        section_markers = {
            "patient_info": ["patient information", "patient details", "demographics", "personal info", "patient data"],
            "diagnosis": ["diagnosis", "clinical notes", "medical notes", "assessment", "clinical impression"],
            "services": ["services", "procedures", "treatment", "service provided", "items", "procedures done"],
            "billing": ["billing", "charges", "payment", "amount", "cost", "fee", "invoice"],
            "signatures": ["signature", "declaration", "consent", "approval", "authorised by", "certified by"],
            "documents": ["attachments", "documents", "supporting documents", "uploads", "enclosures"],
        }
        for section, markers in section_markers.items():
            for marker in markers:
                if marker in text_lower:
                    sections[section]["found"] = True
                    break
        for line in lines:
            line_lower = line.lower()
            if any(m in line_lower for m in section_markers["patient_info"]):
                if re.search(r'\d{6,10}', line) or re.search(r'[A-Z][a-z]+\s+[A-Z][a-z]+', line):
                    sections["patient_info"]["fields"].append(line.strip())
            if any(m in line_lower for m in section_markers["services"]):
                if re.search(r'\d+\.\d{2}', line) or re.search(r'[A-Z]{2,}-[A-Z0-9]+', line):
                    sections["services"]["fields"].append(line.strip())
        return sections

    def _normalize_date(self, date_str):
        """Convert various date formats to YYYY-MM-DD"""
        if not date_str:
            return ""
        date_str = str(date_str).strip()
        # Clean common OCR artifacts
        date_str = re.sub(r'[^\d\/\-\.\w\s]', '', date_str)
        formats = [
            ("%m/%d/%Y", "%Y-%m-%d"),
            ("%d/%m/%Y", "%Y-%m-%d"),
            ("%m-%d-%Y", "%Y-%m-%d"),
            ("%d-%m-%Y", "%Y-%m-%d"),
            ("%Y-%m-%d", "%Y-%m-%d"),
            ("%m/%d/%y", "%Y-%m-%d"),
            ("%d/%m/%y", "%Y-%m-%d"),
            ("%B %d, %Y", "%Y-%m-%d"),
            ("%d %B %Y", "%Y-%m-%d"),
            ("%b %d, %Y", "%Y-%m-%d"),
            ("%d %b %Y", "%Y-%m-%d"),
            ("%d.%m.%Y", "%Y-%m-%d"),
            ("%Y.%m.%d", "%Y-%m-%d"),
        ]
        for input_fmt, output_fmt in formats:
            try:
                dt = datetime.strptime(date_str, input_fmt)
                return dt.strftime(output_fmt)
            except:
                continue
        return date_str

    def _extract_amount(self, text):
        """Extract amount with better handling of KES/currency formats"""
        # Look for KES amounts
        kes_patterns = [
            r'KES\s*[:\s]*([\d,]+\.?\d*)',
            r'KSh\s*[:\s]*([\d,]+\.?\d*)',
            r'Kenya\s*Shillings\s*[:\s]*([\d,]+\.?\d*)',
            r'Amount\s*[:\s]*KES\s*([\d,]+\.?\d*)',
            r'Total\s*[:\s]*KES\s*([\d,]+\.?\d*)',
        ]
        for pattern in kes_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).replace(',', '').strip()
        return None

    def parse_claim_form(self, text):
        """
        Parse extracted text into structured claim data.
        Uses multiple strategies: regex patterns, line-pair extraction,
        adjacent-line extraction, and service code detection.
        """
        data = {}
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        full_text = text

        # Strategy 1: Regex patterns on full text and per line
        patterns = {
            "patient_id": [
                r"Patient\s*ID[\s:]*([0-9]{6,10})",
                r"ID\s*Number[\s:]*([0-9]{6,10})",
                r"National\s*ID[\s:]*([0-9]{6,10})",
                r"ID[\s:]*([0-9]{8})",
                r"ID[\s#:]*([0-9]+)",
                r"File\s*No[\s:.]*([0-9]+)",
                r"MRN[\s:]*([0-9]+)",
                r"National\s*ID\s*No[\s:.]*([0-9]+)",
                r"ID\s*No[\s:.]*([0-9]+)",
            ],
            "patient_name": [
                r"Name[\s:]*([A-Za-z]+\s+[A-Za-z]+(?:\s+[A-Za-z]+)?)",
                r"Patient\s*Name[\s:]*([A-Za-z]+\s+[A-Za-z]+(?:\s+[A-Za-z]+)?)",
                r"Full\s*Name[\s:]*([A-Za-z]+\s+[A-Za-z]+(?:\s+[A-Za-z]+)?)",
                r"Patient[\s:]*([A-Za-z]+\s+[A-Za-z]+(?:\s+[A-Za-z]+)?)",
            ],
            "patient_phone": [
                r"Phone[\s:]*(\+?254[0-9]{9}|07[0-9]{8}|\+254[0-9]{9})",
                r"Mobile[\s:]*(\+?254[0-9]{9}|07[0-9]{8})",
                r"Tel[\s:.]*(\+?254[0-9]{9}|07[0-9]{8})",
                r"Contact[\s:]*(\+?254[0-9]{9}|07[0-9]{8})",
                r"Phone\s*No[\s:]*(\+?254[0-9]{9}|07[0-9]{8})",
            ],
            "service_date": [
                r"Date[\s:]*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
                r"Service\s*Date[\s:]*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
                r"Visit\s*Date[\s:]*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
                r"Date[\s:]*(\d{4}-\d{2}-\d{2})",
                r"Date[\s:]*([A-Za-z]+\s+\d{1,2},?\s*\d{4})",
                r"Date\s*of\s*Service[\s:]*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
            ],
            "facility_code": [
                r"Facility[\s:]*([A-Z0-9-]{3,10})",
                r"Code[\s:]*([A-Z]{2,4}\d{3,5})",
                r"Clinic[\s:]*([A-Za-z0-9\s]+)",
                r"Facility\s*Code[\s:]*([A-Z0-9-]+)",
            ],
            "doctor": [
                r"Doctor[\s:]*([A-Za-z]+\s*[A-Za-z.]*\s*[A-Za-z]+)",
                r"Physician[\s:]*([A-Za-z]+\s*[A-Za-z.]*\s*[A-Za-z]+)",
                r"Dr[\.\s]*([A-Za-z]+\s*[A-Za-z]*)",
                r"Attending[\s:]*([A-Za-z]+\s*[A-Za-z.]*)",
                r"Consultant[\s:]*([A-Za-z]+\s*[A-Za-z.]*)",
                r"Medical\s*Officer[\s:]*([A-Za-z]+\s*[A-Za-z.]*)",
            ],
            "kmpdb": [
                r"KMPDB[\s:]*(\d{6})",
                r"Lic[\.\s#:]*(\d{5,7})",
                r"License[\s#:]*(\d{5,7})",
                r"Registration[\s#:]*(\d{5,7})",
                r"MD[\s,]*Lic[\.\s#:]*(\d{5,7})",
                r"Reg[\.\s#:]*(\d{5,7})",
                r"Practicing[\s#:]*(\d{5,7})",
            ],
            "diagnosis": [
                r"ICD-?10[\s:]*([A-Z]\d{2}\.?\d*)",
                r"Diagnosis[\s:]*.*?([A-Z]\d{2}\.?\d*)",
                r"DX[\s:]*([A-Z]\d{2}\.?\d*)",
                r"\(ICD-?10[\s:]*([A-Z]\d{2}\.?\d*)\)",
                r"Primary\s*Diagnosis[\s:]*([A-Z]\d{2}\.?\d*)",
                r"Final\s*Diagnosis[\s:]*([A-Z]\d{2}\.?\d*)",
            ],
            "amount": [
                r"Amount[\s:]*[KES\s]*([\d,.]+)",
                r"Total[\s:]*[KES\s]*([\d,.]+)",
                r"KES[\s:]*([\d,.]+)",
                r"Bill[\s:]*[KES\s]*([\d,.]+)",
                r"Fee[\s:]*[KES\s]*([\d,.]+)",
                r"Charges[\s:]*[KES\s]*([\d,.]+)",
                r"Total\s*Amount[\s:]*([\d,.]+)",
                r"Grand\s*Total[\s:]*([\d,.]+)",
            ],
        }

        for field, regex_list in patterns.items():
            for pattern in regex_list:
                match = re.search(pattern, full_text, re.IGNORECASE)
                if not match:
                    for line in lines:
                        match = re.search(pattern, line, re.IGNORECASE)
                        if match:
                            break
                if match:
                    value = match.group(1).strip()
                    value = self._clean_value(value)
                    if value and len(value) > 1:
                        if field == "service_date":
                            value = self._normalize_date(value)
                        elif field == "amount":
                            value = value.replace(',', '').replace(' ', '')
                        elif field == "kmpdb":
                            value = re.sub(r'[^\d]', '', value)
                            if len(value) >= 5 and len(value) <= 7:
                                value = value[:6] if len(value) > 6 else value
                        data[field] = value
                        break

        # Strategy 1b: Try KES-specific amount extraction
        if "amount" not in data or not data["amount"]:
            kes_amount = self._extract_amount(full_text)
            if kes_amount:
                data["amount"] = kes_amount

        # Strategy 2: Line-pair extraction
        line_pair_data = self._extract_from_line_pairs(lines)
        for k, v in line_pair_data.items():
            if k not in data or not data[k]:
                data[k] = v

        # Strategy 3: Adjacent line extraction
        adjacent_data = self._extract_from_adjacent_lines(lines)
        for k, v in adjacent_data.items():
            if k not in data or not data[k]:
                data[k] = v

        # Strategy 4: Auto-detect service codes
        detected_codes = self._detect_service_codes_in_text(full_text, lines)
        if detected_codes:
            data["detected_service_codes"] = detected_codes

        # Strategy 5: Detect sections
        sections = self._detect_sections(full_text, lines)
        data["document_sections"] = sections

        # Strategy 6: Detect missing fields
        missing = []
        expected_fields = ["patient_id", "patient_name", "service_date", "doctor", "kmpdb", "diagnosis", "amount"]
        for field in expected_fields:
            if field not in data or not data[field]:
                missing.append(field.replace("_", " ").title())
        if missing:
            data["missing_fields"] = missing

        return data

# ============================================================
# HELPER FUNCTIONS
# ============================================================
def get_all_tariffs():
    """Get all tariff codes from database"""
    conn = get_db_connection()
    df = pd.read_sql_query("SELECT * FROM sha_tariff ORDER BY category, service_code", conn)
    conn.close()
    return df

def get_all_icd10():
    """Get all ICD-10 codes from database"""
    conn = get_db_connection()
    df = pd.read_sql_query("SELECT * FROM icd10_codes ORDER BY category, code", conn)
    conn.close()
    return df

def get_hospital_claims(hospital_name):
    """Get claims for a specific hospital"""
    conn = get_db_connection()
    df = pd.read_sql_query(
        "SELECT * FROM claims WHERE hospital_name = ? ORDER BY timestamp DESC",
        conn, params=(hospital_name,)
    )
    conn.close()
    return df

def get_all_hospitals():
    """Get all hospitals"""
    conn = get_db_connection()
    df = pd.read_sql_query("SELECT * FROM hospitals ORDER BY hospital_name", conn)
    conn.close()
    return df

def get_system_stats():
    """Get system-wide statistics"""
    conn = get_db_connection()
    stats = {}
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM hospitals WHERE status = 'active'")
    stats["active_hospitals"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM claims")
    stats["total_claims"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM claims WHERE status = 'approved'")
    stats["approved_claims"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM claims WHERE status = 'rejected'")
    stats["rejected_claims"] = cursor.fetchone()[0]
    cursor.execute("SELECT AVG(rejection_score) FROM claims WHERE rejection_score IS NOT NULL")
    result = cursor.fetchone()[0]
    stats["avg_score"] = round(result, 1) if result else 0
    cursor.execute("SELECT COUNT(*) FROM sha_tariff")
    stats["total_tariffs"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM icd10_codes")
    stats["total_icd10"] = cursor.fetchone()[0]
    conn.close()
    return stats

def save_claim(claim_data):
    """Save a claim to the database"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO claims 
        (hospital_name, patient_id, patient_name, patient_phone, service_date, service_codes, 
         diagnosis_code, diagnosis_description, attending_doctor, doctor_kmpdb, 
         facility_code, billed_amount, rejection_score, errors_found, status, 
         documents, signatures, custom_fields, service_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        claim_data["hospital_name"],
        claim_data["patient_id"],
        claim_data["patient_name"],
        claim_data.get("patient_phone", ""),
        claim_data["service_date"],
        str(claim_data["service_codes"]),
        claim_data["diagnosis_code"],
        claim_data.get("diagnosis_description", ""),
        claim_data.get("attending_doctor", ""),
        claim_data.get("doctor_kmpdb", ""),
        claim_data.get("facility_code", ""),
        claim_data["billed_amount"],
        claim_data.get("rejection_score", 0),
        json.dumps(claim_data.get("errors_found", [])),
        claim_data.get("status", "pending"),
        json.dumps(claim_data.get("documents", {})),
        json.dumps(claim_data.get("signatures", {})),
        json.dumps(claim_data.get("custom_data", {})),
        claim_data.get("service_type", "")
    ))
    claim_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return claim_id

def update_claim_status(claim_id, status):
    """Update claim status"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE claims SET status = ? WHERE claim_id = ?", (status, claim_id))
    conn.commit()
    conn.close()

def get_claim_by_id(claim_id):
    """Get a single claim by ID"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM claims WHERE claim_id = ?", (claim_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def generate_claim_report_html(claim_data, validation_results, hospital_name, hospital_info=None):
    """Generate a professional HTML claim report for download/printing"""
    score = validation_results.get("score", 0)
    status = validation_results.get("score_status", "PENDING")

    if score >= 90:
        stamp_class = "stamp-approved"
        stamp_text = "APPROVED FOR SUBMISSION"
    elif score >= 70:
        stamp_class = "stamp-pending"
        stamp_text = "REVIEW REQUIRED"
    else:
        stamp_class = "stamp-rejected"
        stamp_text = "REJECTED - DO NOT SUBMIT"

    errors = validation_results.get("errors", [])
    warnings = validation_results.get("warnings", [])

    errors_html = ""
    if errors:
        errors_html += "<h3>Critical Errors</h3><table class='report-table'><tr><th>Field</th><th>Issue</th><th>Penalty</th></tr>"
        for e in errors:
            errors_html += f"<tr><td>{e.get('field', 'N/A')}</td><td>{e.get('message', 'N/A')}</td><td>-{e.get('points', 0)} pts</td></tr>"
        errors_html += "</table>"

    warnings_html = ""
    if warnings:
        warnings_html += "<h3>Warnings</h3><table class='report-table'><tr><th>Field</th><th>Issue</th><th>Penalty</th></tr>"
        for w in warnings:
            warnings_html += f"<tr><td>{w.get('field', 'N/A')}</td><td>{w.get('message', 'N/A')}</td><td>-{w.get('points', 0)} pts</td></tr>"
        warnings_html += "</table>"

    svc_codes = claim_data.get("service_codes", [])
    quantities = claim_data.get("service_quantities", {})
    expected = claim_data.get("expected_total", 0)
    svc_html = "<table class='report-table'><tr><th>Service Code</th><th>Qty</th><th>Unit Price</th><th>Line Total</th></tr>"
    conn = get_db_connection()
    cursor = conn.cursor()
    for code in svc_codes:
        cursor.execute("SELECT description, outpatient_limit, inpatient_limit FROM sha_tariff WHERE service_code = ?", (code,))
        svc = cursor.fetchone()
        if svc:
            price = float(svc["outpatient_limit"] or svc["inpatient_limit"] or 0)
            qty = quantities.get(code, 1)
            line_total = price * qty
            svc_html += f"<tr><td>{code} - {svc['description']}</td><td>{qty}</td><td>KES {price:,.2f}</td><td>KES {line_total:,.2f}</td></tr>"
        else:
            svc_html += f"<tr><td>{code}</td><td>{quantities.get(code, 1)}</td><td>N/A</td><td>N/A</td></tr>"
    conn.close()
    svc_html += f"<tr style='background:#e9ecef;font-weight:bold'><td colspan='3'>Expected Total</td><td>KES {expected:,.2f}</td></tr></table>"

    docs = claim_data.get("documents", {})
    docs_html = "<ul>"
    for doc_name, doc_file in docs.items():
        status_icon = "✅" if doc_file else "❌"
        docs_html += f"<li>{status_icon} {doc_name}</li>"
    docs_html += "</ul>"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>SHA Claim Report - {claim_data.get('patient_name', 'Unknown')}</title>
    <style>
        body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 0; padding: 20px; background: #f5f5f5; }}
        .report {{ max-width: 800px; margin: 0 auto; background: white; padding: 40px; border: 1px solid #ddd; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
        .report-header {{ text-align: center; border-bottom: 3px solid #1a5276; padding-bottom: 20px; margin-bottom: 30px; }}
        .report-header h1 {{ color: #1a5276; margin: 0; font-size: 1.8rem; }}
        .report-header h2 {{ color: #5d6d7e; margin: 5px 0 0; font-size: 1.1rem; font-weight: normal; }}
        .stamp {{ display: inline-block; padding: 10px 30px; border: 3px solid; border-radius: 5px; font-weight: bold; font-size: 1.1rem; margin: 15px 0; }}
        .stamp-approved {{ border-color: #27ae60; color: #27ae60; }}
        .stamp-pending {{ border-color: #f39c12; color: #f39c12; }}
        .stamp-rejected {{ border-color: #e74c3c; color: #e74c3c; }}
        .score-box {{ background: #f8f9fa; padding: 15px; border-radius: 5px; margin: 15px 0; text-align: center; }}
        .score-box .score {{ font-size: 2.5rem; font-weight: bold; color: #1a5276; }}
        .section {{ margin: 25px 0; }}
        .section h3 {{ color: #1a5276; border-bottom: 2px solid #e9ecef; padding-bottom: 8px; margin-bottom: 15px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 10px 0; }}
        table th {{ background: #1a5276; color: white; padding: 10px; text-align: left; font-weight: 600; }}
        table td {{ padding: 10px; border-bottom: 1px solid #dee2e6; }}
        table tr:nth-child(even) {{ background: #f8f9fa; }}
        .footer {{ margin-top: 40px; padding-top: 20px; border-top: 2px solid #1a5276; font-size: 0.85rem; color: #6c757d; text-align: center; }}
        .signature-line {{ border-top: 1px solid #333; width: 200px; margin-top: 40px; padding-top: 5px; }}
        @media print {{ body {{ background: white; }} .report {{ box-shadow: none; border: none; }} }}
    </style>
</head>
<body>
    <div class="report">
        <div class="report-header">
            <h1>🏥 SHA Claim Guard</h1>
            <h2>Kenya Social Health Authority - Claim Validation Report</h2>
            <div class="stamp {stamp_class}">{stamp_text}</div>
        </div>

        <div class="score-box">
            <div class="score">{score}%</div>
            <div>Rejection Risk Score</div>
        </div>

        <div class="section">
            <h3>Hospital Information</h3>
            <table>
                <tr><td><strong>Hospital Name:</strong></td><td>{hospital_name}</td></tr>
                <tr><td><strong>Facility Code:</strong></td><td>{claim_data.get('facility_code', 'N/A')}</td></tr>
                <tr><td><strong>Report Generated:</strong></td><td>{now}</td></tr>
            </table>
        </div>

        <div class="section">
            <h3>Patient Information</h3>
            <table>
                <tr><td><strong>Patient ID:</strong></td><td>{claim_data.get('patient_id', 'N/A')}</td></tr>
                <tr><td><strong>Patient Name:</strong></td><td>{claim_data.get('patient_name', 'N/A')}</td></tr>
                <tr><td><strong>Phone Number:</strong></td><td>{claim_data.get('patient_phone', 'N/A')}</td></tr>
                <tr><td><strong>Service Date:</strong></td><td>{claim_data.get('service_date', 'N/A')}</td></tr>
            </table>
        </div>

        <div class="section">
            <h3>Clinical Information</h3>
            <table>
                <tr><td><strong>Primary Diagnosis (ICD-10):</strong></td><td>{claim_data.get('diagnosis_code', 'N/A')}</td></tr>
                <tr><td><strong>Diagnosis Description:</strong></td><td>{claim_data.get('diagnosis_description', 'N/A')}</td></tr>
                <tr><td><strong>Attending Doctor:</strong></td><td>{claim_data.get('attending_doctor', 'N/A')}</td></tr>
                <tr><td><strong>Doctor KMPDB:</strong></td><td>{claim_data.get('doctor_kmpdb', 'N/A')}</td></tr>
            </table>
        </div>

        <div class="section">
            <h3>Services Provided</h3>
            {svc_html}
        </div>

        <div class="section">
            <h3>Billing</h3>
            <table>
                <tr><td><strong>Expected Total (Qty × Unit Price):</strong></td><td>KES {claim_data.get('expected_total', 0):,.2f}</td></tr>
                <tr><td><strong>Total Billed Amount:</strong></td><td>KES {claim_data.get('billed_amount', 0):,.2f}</td></tr>
                <tr><td><strong>Variance:</strong></td><td>{((claim_data.get('billed_amount', 0) - claim_data.get('expected_total', 0)) / claim_data.get('expected_total', 1) * 100):+.1f}%</td></tr>
            </table>
        </div>

        <div class="section">
            <h3>Attached Documents</h3>
            {docs_html}
        </div>

        {errors_html}
        {warnings_html}

        <div class="section">
            <h3>Sign-off</h3>
            <table>
                <tr><td><strong>Patient Consent:</strong></td><td>{"✅ Obtained" if claim_data.get('signatures', {}).get('patient') else "❌ Not Obtained"}</td></tr>
                <tr><td><strong>Doctor Signature:</strong></td><td>{"✅ Signed" if claim_data.get('signatures', {}).get('doctor') else "❌ Not Signed"}</td></tr>
            </table>
            <div style="margin-top: 30px;">
                <div class="signature-line">Doctor Signature & Date</div>
            </div>
        </div>

        <div class="footer">
            <p><strong>SHA Claim Guard v1.0</strong> - Kenya Social Health Authority Claim Pre-Validation System</p>
            <p>This report was generated automatically. Please review all details before SHA submission.</p>
            <p>Generated on: {now}</p>
        </div>
    </div>
</body>
</html>"""
    return html

# ============================================================
# PAGE COMPONENTS
# ============================================================

def login_page():
    """Hospital user and admin login page - SECURED (no exposed passwords)"""
    st.markdown("<div class='main-header'>🏥 SHA Claim Guard</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Kenya Social Health Authority - Claim Validation System</div>", unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.markdown("### Login")
        with st.form("login_form"):
            hospital_name = st.text_input("Hospital Name", placeholder="Enter hospital name")
            password = st.text_input("Password", type="password", placeholder="Enter password")
            submitted = st.form_submit_button("Login", use_container_width=True)
            if submitted:
                if not hospital_name or not password:
                    st.error("Please enter both hospital name and password")
                    return
                user = authenticate_user(hospital_name, password)
                if user:
                    st.session_state.authenticated = True
                    st.session_state.user = user
                    st.session_state.is_admin = is_admin(hospital_name)
                    log_action("LOGIN", hospital_name)
                    st.success(f"Welcome, {hospital_name}!")
                    st.rerun()
                else:
                    st.error("Invalid credentials or account banned. Contact admin.")
                    log_action("LOGIN_FAILED", hospital_name)
        st.markdown("---")
        with st.expander("❓ Need Help?"):
            st.markdown("""
            **Forgot your password?** Contact the system administrator.  
            **New hospital?** The admin can create an account for you.  
            **Having trouble logging in?** Make sure your account is active and not banned.
            """)

def hospital_dashboard():
    """Hospital user dashboard with refresh button"""
    user = st.session_state.user
    hospital_name = user["hospital_name"]
    st.markdown(f"<div class='main-header'>🏥 {hospital_name}</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Hospital Dashboard & Claim Management</div>", unsafe_allow_html=True)

    col_refresh, _ = st.columns([1, 5])
    with col_refresh:
        if st.button("🔄 Refresh", use_container_width=True):
            st.session_state.refresh_trigger += 1
            st.rerun()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM claims WHERE hospital_name = ?", (hospital_name,))
    total_claims = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM claims WHERE hospital_name = ? AND status = 'approved'", (hospital_name,))
    approved = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM claims WHERE hospital_name = ? AND status = 'rejected'", (hospital_name,))
    rejected = cursor.fetchone()[0]
    cursor.execute("SELECT AVG(rejection_score) FROM claims WHERE hospital_name = ? AND rejection_score IS NOT NULL", (hospital_name,))
    avg_score = cursor.fetchone()[0] or 0
    cursor.execute("SELECT COUNT(*) FROM claims WHERE hospital_name = ? AND timestamp >= date('now', '-30 days')", (hospital_name,))
    last_30 = cursor.fetchone()[0]
    conn.close()
    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("Total Claims", total_claims)
    with col2:
        st.metric("Approved", approved)
    with col3:
        st.metric("Rejected", rejected)
    with col4:
        st.metric("Avg Score", f"{avg_score:.1f}%")
    with col5:
        st.metric("Last 30 Days", last_30)
    st.markdown("---")
    tab1, tab2, tab3, tab4 = st.tabs(["📋 Claim History", "📊 Analytics", "💰 Tariff Management", "🔧 Settings"])
    with tab1:
        st.subheader("Claim History")
        df = get_hospital_claims(hospital_name)
        if len(df) > 0:
            df_display = df[["claim_id", "patient_id", "patient_name", "service_date", "diagnosis_code", "billed_amount", "rejection_score", "status", "timestamp"]].copy()
            df_display["rejection_score"] = df_display["rejection_score"].fillna(0).round(1)
            def color_status(val):
                if val == "approved": return "background-color: #d5f4e6"
                elif val == "rejected": return "background-color: #fadbd8"
                else: return "background-color: #fef9e7"
            st.dataframe(df_display.style.map(color_status, subset=["status"]), use_container_width=True)

            st.markdown("---")
            st.subheader("View Claim Details")
            claim_ids = [""] + df["claim_id"].tolist()
            selected_claim_id = st.selectbox("Select Claim ID to view details", claim_ids)
            if selected_claim_id:
                claim = get_claim_by_id(selected_claim_id)
                if claim:
                    with st.expander(f"Claim #{claim['claim_id']} - {claim['patient_name']}", expanded=True):
                        col_a, col_b = st.columns(2)
                        with col_a:
                            st.markdown(f"**Patient ID:** {claim['patient_id']}")
                            st.markdown(f"**Patient Name:** {claim['patient_name']}")
                            st.markdown(f"**Phone:** {claim.get('patient_phone', 'N/A')}")
                            st.markdown(f"**Service Date:** {claim['service_date']}")
                            st.markdown(f"**Diagnosis:** {claim['diagnosis_code']}")
                        with col_b:
                            st.markdown(f"**Doctor:** {claim.get('attending_doctor', 'N/A')}")
                            st.markdown(f"**KMPDB:** {claim.get('doctor_kmpdb', 'N/A')}")
                            st.markdown(f"**Amount:** KES {claim['billed_amount']:,.2f}")
                            st.markdown(f"**Score:** {claim['rejection_score']}%")
                            status_color = "🟢" if claim['status'] == 'approved' else "🔴" if claim['status'] == 'rejected' else "🟡"
                            st.markdown(f"**Status:** {status_color} {claim['status'].upper()}")

                        if st.button("📄 Generate Report", key=f"report_{claim['claim_id']}"):
                            report_html = generate_claim_report_html(
                                {
                                    "hospital_name": claim["hospital_name"],
                                    "patient_id": claim["patient_id"],
                                    "patient_name": claim["patient_name"],
                                    "patient_phone": claim.get("patient_phone", ""),
                                    "service_date": claim["service_date"],
                                    "service_codes": safe_parse(claim["service_codes"], []),
                                    "diagnosis_code": claim["diagnosis_code"],
                                    "diagnosis_description": claim.get("diagnosis_description", ""),
                                    "attending_doctor": claim.get("attending_doctor", ""),
                                    "doctor_kmpdb": claim.get("doctor_kmpdb", ""),
                                    "facility_code": claim.get("facility_code", ""),
                                    "billed_amount": claim["billed_amount"],
                                    "documents": safe_parse(claim["documents"], {}),
                                    "signatures": safe_parse(claim["signatures"], {}),
                                },
                                {
                                    "score": claim["rejection_score"],
                                    "score_status": "APPROVED" if claim["status"] == "approved" else "REJECTED" if claim["status"] == "rejected" else "PENDING",
                                    "errors": [],
                                    "warnings": [],
                                },
                                hospital_name
                            )
                            st.download_button(
                                "📥 Download Claim Report",
                                report_html,
                                f"claim_report_{claim['claim_id']}_{claim['patient_name'].replace(' ', '_')}.html",
                                "text/html",
                                key=f"dl_report_{claim['claim_id']}"
                            )

            csv = df_display.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export to CSV", csv, f"claims_{hospital_name.replace(' ', '_')}.csv", "text/csv")
        else:
            st.info("No claims submitted yet. Use the Claim Validator to submit claims.")

    with tab2:
        st.subheader("Rejection Pattern Analysis")
        if len(df) > 0:
            status_counts = df["status"].value_counts().reset_index()
            status_counts.columns = ["Status", "Count"]
            fig = px.pie(status_counts, values="Count", names="Status", title="Claim Status Distribution")
            st.plotly_chart(fig, use_container_width=True)
            if "timestamp" in df.columns and "rejection_score" in df.columns:
                df["timestamp"] = pd.to_datetime(df["timestamp"])
                df_monthly = df.groupby(df["timestamp"].dt.to_period("M")).agg({"rejection_score": "mean", "claim_id": "count"}).reset_index()
                df_monthly["timestamp"] = df_monthly["timestamp"].astype(str)
                fig2 = px.line(df_monthly, x="timestamp", y="rejection_score", title="Average Rejection Score Trend")
                st.plotly_chart(fig2, use_container_width=True)
            all_errors = []
            for _, row in df.iterrows():
                if row["errors_found"]:
                    try:
                        errors = safe_parse(row["errors_found"], [])
                        if isinstance(errors, list):
                            for err in errors:
                                if isinstance(err, dict):
                                    all_errors.append(err.get("field", "Unknown"))
                    except:
                        pass
            if all_errors:
                error_counts = pd.Series(all_errors).value_counts().head(10).reset_index()
                error_counts.columns = ["Error Type", "Count"]
                fig3 = px.bar(error_counts, x="Error Type", y="Count", title="Top 10 Common Errors")
                st.plotly_chart(fig3, use_container_width=True)
        else:
            st.info("No data available for analysis yet.")
    with tab3:
        tariff_management(hospital_name)
    with tab4:
        hospital_settings(hospital_name)

def tariff_management(hospital_name):
    """Tariff and ICD-10 management for hospitals"""
    st.subheader("SHA Tariff Management")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Current Tariff Codes**")
        df = get_all_tariffs()
        if len(df) > 0:
            st.dataframe(df, use_container_width=True)
            csv = df.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export Tariff", csv, "sha_tariff.csv", "text/csv")
        else:
            st.warning("No tariff data loaded. Run load_tariffs.py first.")
    with col2:
        st.markdown("**Add New Service Code**")
        with st.form("add_tariff"):
            code = st.text_input("Service Code", placeholder="e.g., CONSULT-NEW")
            desc = st.text_input("Description", placeholder="Service description")
            category = st.selectbox("Category", ["outpatient", "inpatient", "lab", "pharmacy", "surgery", "maternity", "imaging", "dental"])
            op_limit = st.number_input("Outpatient Limit (KES)", min_value=0.0, value=0.0)
            ip_limit = st.number_input("Inpatient Limit (KES)", min_value=0.0, value=0.0)
            copay = st.number_input("Copay %", min_value=0.0, max_value=100.0, value=0.0)
            preauth = st.checkbox("Requires Pre-authorization")
            submitted = st.form_submit_button("Add Service Code")
            if submitted:
                if code and desc:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    try:
                        cursor.execute("""
                            INSERT OR REPLACE INTO sha_tariff 
                            (service_code, description, category, outpatient_limit, inpatient_limit, 
                             copay_percent, requires_preauth, valid_from_date, valid_until_date, created_by)
                            VALUES (?, ?, ?, ?, ?, ?, ?, date('now'), '2026-12-31', ?)
                        """, (code.upper(), desc, category, op_limit if op_limit > 0 else None, 
                                ip_limit if ip_limit > 0 else None, copay, 1 if preauth else 0, hospital_name))
                        conn.commit()
                        st.success(f"Service code {code.upper()} added successfully!")
                        log_action("ADD_TARIFF", hospital_name, code.upper())
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()
                else:
                    st.error("Service code and description are required")
    st.markdown("---")
    st.subheader("ICD-10 Code Management")
    col3, col4 = st.columns(2)
    with col3:
        st.markdown("**Current ICD-10 Codes**")
        df_icd = get_all_icd10()
        if len(df_icd) > 0:
            st.dataframe(df_icd, use_container_width=True)
            csv = df_icd.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export ICD-10", csv, "icd10_codes.csv", "text/csv")
        else:
            st.warning("No ICD-10 data loaded. Run load_tariffs.py first.")
    with col4:
        st.markdown("**Add New ICD-10 Code**")
        with st.form("add_icd10"):
            code = st.text_input("ICD-10 Code", placeholder="e.g., A00.1")
            desc = st.text_input("Description", placeholder="Diagnosis description")
            category = st.text_input("Category", placeholder="e.g., infectious, respiratory")
            common_svcs = st.text_input("Common Service Codes (comma-separated)", placeholder="CONSULT-GEN, LAB-CBC")
            submitted = st.form_submit_button("Add ICD-10 Code")
            if submitted:
                if code and desc and category:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    try:
                        svc_list = [s.strip() for s in common_svcs.split(",")] if common_svcs else []
                        cursor.execute("""
                            INSERT OR REPLACE INTO icd10_codes 
                            (code, description, category, common_service_codes, created_by)
                            VALUES (?, ?, ?, ?, ?)
                        """, (code.upper(), desc, category.lower(), str(svc_list), hospital_name))
                        conn.commit()
                        st.success(f"ICD-10 code {code.upper()} added successfully!")
                        log_action("ADD_ICD10", hospital_name, code.upper())
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()
                else:
                    st.error("Code, description, and category are required")
    st.markdown("---")
    st.subheader("Bulk Upload")
    col5, col6 = st.columns(2)
    with col5:
        st.markdown("**Upload Tariff CSV**")
        tariff_file = st.file_uploader("Select CSV file", type=["csv"], key="tariff_upload")
        if tariff_file:
            try:
                df_upload = pd.read_csv(tariff_file)
                st.write(f"Preview ({len(df_upload)} rows):")
                st.dataframe(df_upload.head(), use_container_width=True)
                if st.button("Load Tariff Data", key="load_tariff_btn"):
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    loaded = 0
                    for _, row in df_upload.iterrows():
                        try:
                            cursor.execute("""
                                INSERT OR REPLACE INTO sha_tariff 
                                (service_code, description, category, outpatient_limit, inpatient_limit, 
                                 copay_percent, requires_preauth, valid_from_date, valid_until_date, created_by)
                                VALUES (?, ?, ?, ?, ?, ?, ?, date('now'), '2026-12-31', ?)
                            """, (
                                str(row.get("service_code", "")).upper(),
                                str(row.get("description", "")),
                                str(row.get("category", "outpatient")),
                                float(row.get("outpatient_limit", 0)) if pd.notna(row.get("outpatient_limit")) else None,
                                float(row.get("inpatient_limit", 0)) if pd.notna(row.get("inpatient_limit")) else None,
                                float(row.get("copay_percent", 0)),
                                1 if row.get("requires_preauth", False) else 0,
                                hospital_name
                            ))
                            loaded += 1
                        except Exception as e:
                            st.warning(f"Row error: {e}")
                    conn.commit()
                    conn.close()
                    st.success(f"Loaded {loaded} tariff codes!")
                    log_action("BULK_UPLOAD_TARIFF", hospital_name, f"{loaded} codes")
            except Exception as e:
                st.error(f"File error: {e}")
    with col6:
        st.markdown("**Upload ICD-10 CSV**")
        icd_file = st.file_uploader("Select CSV file", type=["csv"], key="icd_upload")
        if icd_file:
            try:
                df_upload = pd.read_csv(icd_file)
                st.write(f"Preview ({len(df_upload)} rows):")
                st.dataframe(df_upload.head(), use_container_width=True)
                if st.button("Load ICD-10 Data", key="load_icd_btn"):
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    loaded = 0
                    for _, row in df_upload.iterrows():
                        try:
                            svc_list = str(row.get("common_service_codes", "")).split(",") if pd.notna(row.get("common_service_codes")) else []
                            cursor.execute("""
                                INSERT OR REPLACE INTO icd10_codes 
                                (code, description, category, common_service_codes, created_by)
                                VALUES (?, ?, ?, ?, ?)
                            """, (
                                str(row.get("code", "")).upper(),
                                str(row.get("description", "")),
                                str(row.get("category", "")).lower(),
                                str(svc_list),
                                hospital_name
                            ))
                            loaded += 1
                        except Exception as e:
                            st.warning(f"Row error: {e}")
                    conn.commit()
                    conn.close()
                    st.success(f"Loaded {loaded} ICD-10 codes!")
                    log_action("BULK_UPLOAD_ICD10", hospital_name, f"{loaded} codes")
            except Exception as e:
                st.error(f"File error: {e}")

def hospital_settings(hospital_name):
    """Hospital settings and document templates"""
    st.subheader("Hospital Settings")
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM hospitals WHERE hospital_name = ?", (hospital_name,))
    hospital = cursor.fetchone()
    if hospital:
        st.markdown("**Profile Information**")
        col1, col2 = st.columns(2)
        with col1:
            st.text_input("Hospital Name", value=hospital["hospital_name"], disabled=True)
            st.text_input("County", value=hospital["county"], disabled=True)
        with col2:
            st.text_input("Email", value=hospital["contact_email"] or "")
            st.text_input("Phone", value=hospital["contact_phone"] or "")
    st.markdown("---")
    st.subheader("Document Templates")
    st.markdown("Customize required documents for each service type")
    service_types = ["outpatient", "inpatient", "maternity", "surgery", "lab", "pharmacy", "imaging", "dental"]
    for svc_type in service_types:
        with st.expander(f"📄 {svc_type.title()} Documents"):
            cursor.execute(
                "SELECT required_documents FROM document_templates WHERE service_type = ? AND hospital_name = ?",
                (svc_type, hospital_name)
            )
            custom = cursor.fetchone()
            if not custom:
                cursor.execute(
                    "SELECT required_documents FROM document_templates WHERE service_type = ? AND hospital_name = 'SYSTEM'",
                    (svc_type,)
                )
                default = cursor.fetchone()
                current_docs = safe_parse(default["required_documents"], [])
            else:
                current_docs = safe_parse(custom["required_documents"], [])
            st.write("Current required documents:")
            for i, doc in enumerate(current_docs):
                col_a, col_b = st.columns([4, 1])
                with col_a:
                    st.text(doc)
                with col_b:
                    if st.button("🗑️", key=f"del_{svc_type}_{i}"):
                        current_docs.pop(i)
                        cursor.execute("""
                            INSERT OR REPLACE INTO document_templates 
                            (hospital_name, service_type, required_documents)
                            VALUES (?, ?, ?)
                        """, (hospital_name, svc_type, str(current_docs)))
                        conn.commit()
                        st.rerun()
            new_doc = st.text_input(f"Add new document for {svc_type}", key=f"new_{svc_type}")
            if st.button(f"Add to {svc_type}", key=f"add_{svc_type}") and new_doc:
                current_docs.append(new_doc)
                cursor.execute("""
                    INSERT OR REPLACE INTO document_templates 
                    (hospital_name, service_type, required_documents)
                    VALUES (?, ?, ?)
                """, (hospital_name, svc_type, str(current_docs)))
                conn.commit()
                st.success(f"Added {new_doc} to {svc_type}")
                st.rerun()
    conn.close()


def form_builder_page():
    """Hospital form builder - design custom claim form layouts"""
    st.markdown("<div class='main-header'>🎨 Form Builder</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Design your hospital's custom claim form layout</div>", unsafe_allow_html=True)

    hospital_name = st.session_state.user["hospital_name"]

    # Tabs: Design | My Templates | Preview
    tab1, tab2, tab3 = st.tabs(["✏️ Design Form", "📋 My Templates", "👁️ Preview"])

    # --- TAB 1: DESIGN FORM ---
    with tab1:
        st.subheader("Build Your Custom Claim Form")
        st.info("Select fields, reorder them, and customize labels. Click 'Save Template' when done.")

        # Initialize session state for builder
        if "builder_fields" not in st.session_state:
            st.session_state.builder_fields = get_default_form_config()
        if "builder_custom_fields" not in st.session_state:
            st.session_state.builder_custom_fields = []

        col_left, col_right = st.columns([2, 1])

        with col_left:
            st.markdown("**Current Form Layout**")

            # Display current fields with reorder and remove
            updated_fields = []
            for i, field in enumerate(st.session_state.builder_fields):
                with st.container():
                    cols = st.columns([4, 2, 2, 1, 1])
                    with cols[0]:
                        new_label = st.text_input(f"Label", value=field.get("label", ""), key=f"fb_label_{i}")
                    with cols[1]:
                        new_required = st.checkbox("Required", value=field.get("required", False), key=f"fb_req_{i}")
                    with cols[2]:
                        if field.get("type") == "text":
                            new_placeholder = st.text_input("Placeholder", value=field.get("placeholder", ""), key=f"fb_ph_{i}")
                        else:
                            new_placeholder = field.get("placeholder", "")
                    with cols[3]:
                        if st.button("⬆️", key=f"fb_up_{i}") and i > 0:
                            st.session_state.builder_fields[i], st.session_state.builder_fields[i-1] =                                 st.session_state.builder_fields[i-1], st.session_state.builder_fields[i]
                            st.rerun()
                    with cols[4]:
                        if st.button("🗑️", key=f"fb_del_{i}"):
                            st.session_state.builder_fields.pop(i)
                            st.rerun()

                    updated_field = field.copy()
                    updated_field["label"] = new_label
                    updated_field["required"] = new_required
                    if new_placeholder:
                        updated_field["placeholder"] = new_placeholder
                    updated_fields.append(updated_field)

            st.session_state.builder_fields = updated_fields

            # Add custom field section
            st.markdown("---")
            st.subheader("Add Custom Field")
            with st.form("add_custom_field"):
                cf_name = st.text_input("Field Name (ID)", placeholder="e.g., patient_occupation")
                cf_label = st.text_input("Display Label", placeholder="e.g., Patient Occupation")
                cf_type = st.selectbox("Field Type", ["text", "number", "date", "checkbox", "textarea", "select"])
                cf_required = st.checkbox("Required?")
                cf_options = st.text_input("Options (comma-separated, for select only)", placeholder="Option1, Option2, Option3")
                add_cf = st.form_submit_button("➕ Add Field")
                if add_cf and cf_name and cf_label:
                    new_field = {
                        "id": cf_name.lower().replace(" ", "_"),
                        "label": cf_label,
                        "type": cf_type,
                        "required": cf_required,
                    }
                    if cf_type == "select" and cf_options:
                        new_field["options"] = [o.strip() for o in cf_options.split(",")]
                    st.session_state.builder_fields.append(new_field)
                    st.success(f"Added {cf_label}")
                    st.rerun()

        with col_right:
            st.markdown("**Available Fields**")
            st.caption("Click to add standard fields")
            available = get_available_form_fields()
            for field in available:
                if not any(f["id"] == field["id"] for f in st.session_state.builder_fields):
                    if st.button(f"➕ {field['label']}", key=f"add_std_{field['id']}", use_container_width=True):
                        st.session_state.builder_fields.append(field.copy())
                        st.rerun()

            st.markdown("---")
            st.markdown("**Actions**")
            template_name = st.text_input("Template Name", value="My Custom Form", key="fb_template_name")

            if st.button("💾 Save Template", use_container_width=True, type="primary"):
                if len(st.session_state.builder_fields) == 0:
                    st.error("Add at least one field before saving")
                else:
                    save_form_template(hospital_name, template_name, st.session_state.builder_fields)
                    st.success(f"Template '{template_name}' saved!")
                    log_action("SAVE_FORM_TEMPLATE", hospital_name, template_name)

            if st.button("🔄 Reset to Default", use_container_width=True):
                st.session_state.builder_fields = get_default_form_config()
                st.rerun()

    # --- TAB 2: MY TEMPLATES ---
    with tab2:
        st.subheader("Your Saved Templates")
        templates = get_all_form_templates(hospital_name)
        if templates:
            for tmpl in templates:
                with st.container():
                    cols = st.columns([3, 2, 2, 1, 1])
                    with cols[0]:
                        st.write(f"**{tmpl['template_name']}**")
                        st.caption(f"Updated: {tmpl['updated_at']}")
                    with cols[1]:
                        config = safe_parse(tmpl['template_config'], [])
                        st.write(f"{len(config)} fields")
                    with cols[2]:
                        status = "🟢 Active" if tmpl['is_active'] else "⚪ Inactive"
                        st.write(status)
                    with cols[3]:
                        if not tmpl['is_active']:
                            if st.button("Activate", key=f"act_{tmpl['template_id']}"):
                                set_active_template(hospital_name, tmpl['template_id'])
                                st.success("Activated!")
                                st.rerun()
                    with cols[4]:
                        if st.button("🗑️", key=f"del_tmpl_{tmpl['template_id']}"):
                            delete_form_template(tmpl['template_id'], hospital_name)
                            st.success("Deleted")
                            st.rerun()
                    st.markdown("---")
        else:
            st.info("No custom templates yet. Design one in the 'Design Form' tab.")

    # --- TAB 3: PREVIEW ---
    with tab3:
        st.subheader("Live Preview of Your Form")
        if st.session_state.builder_fields:
            st.markdown("<div style='border: 2px dashed #1a5276; padding: 20px; border-radius: 10px; background: #f8f9fa;'>", unsafe_allow_html=True)
            st.markdown("**📝 Claim Form Preview**")
            st.markdown("---")

            for field in st.session_state.builder_fields:
                req_marker = " *" if field.get("required") else ""
                label = f"{field['label']}{req_marker}"

                if field["type"] == "text":
                    st.text_input(label, placeholder=field.get("placeholder", ""), disabled=True)
                elif field["type"] == "number":
                    st.number_input(label, min_value=field.get("min", 0), step=field.get("step", 1), disabled=True)
                elif field["type"] == "date":
                    st.date_input(label, disabled=True)
                elif field["type"] == "checkbox":
                    st.checkbox(label, disabled=True)
                elif field["type"] == "textarea":
                    st.text_area(label, disabled=True)
                elif field["type"] == "select":
                    options = field.get("options", ["Option 1", "Option 2"])
                    st.selectbox(label, options, disabled=True)

            st.markdown("</div>", unsafe_allow_html=True)
            st.caption("This is how your form will look in the Claim Validator")
        else:
            st.info("No fields to preview. Add fields in the 'Design Form' tab.")


def feedback_page():
    """User feedback submission page"""
    st.markdown("<div class='main-header'>💬 Feedback</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Help us improve SHA Claim Guard</div>", unsafe_allow_html=True)

    hospital_name = st.session_state.user["hospital_name"]
    user_name = st.session_state.user.get("hospital_name", "User")

    col1, col2 = st.columns([2, 1])

    with col1:
        st.subheader("Submit Feedback")
        with st.form("feedback_form"):
            category = st.selectbox(
                "Category",
                ["bug", "feature_request", "improvement", "praise", "other"],
                format_func=lambda x: {
                    "bug": "🐛 Bug Report",
                    "feature_request": "✨ Feature Request",
                    "improvement": "🔧 Improvement Suggestion",
                    "praise": "👍 Praise / Works Well",
                    "other": "📝 Other"
                }[x]
            )
            severity = st.selectbox(
                "Severity / Priority",
                ["low", "medium", "high", "critical"],
                format_func=lambda x: {
                    "low": "🟢 Low - Minor issue",
                    "medium": "🟡 Medium - Affects workflow",
                    "high": "🟠 High - Significant problem",
                    "critical": "🔴 Critical - System broken"
                }[x]
            )
            page_or_feature = st.selectbox(
                "Which page or feature?",
                ["Claim Validator", "OCR Scanner", "Dashboard", "Form Builder", "Admin Panel", 
                 "Login", "Tariff Management", "Report Generator", "Other / General"]
            )
            message = st.text_area(
                "Your Feedback",
                placeholder="Describe what happened, what you expected, and what actually happened...",
                height=150
            )
            submitted = st.form_submit_button("📤 Submit Feedback", use_container_width=True)

            if submitted:
                if not message or len(message.strip()) < 10:
                    st.error("Please provide at least 10 characters of feedback")
                else:
                    submit_feedback(hospital_name, user_name, category, severity, page_or_feature, message.strip())
                    st.success("Thank you! Your feedback has been submitted successfully.")
                    log_action("SUBMIT_FEEDBACK", hospital_name, f"{category} - {page_or_feature}")

    with col2:
        st.subheader("Your Past Feedback")
        my_feedback = get_feedback(filter_hospital=hospital_name, limit=20)
        if my_feedback:
            for fb in my_feedback:
                with st.container():
                    status_color = {
                        "new": "🔵", "acknowledged": "🟡",
                        "in_progress": "🟠", "resolved": "🟢", "closed": "⚪"
                    }.get(fb["status"], "⚪")
                    st.write(f"{status_color} **{fb['category'].replace('_', ' ').title()}** - {fb['page_or_feature']}")
                    st.caption(f"{fb['message'][:80]}..." if len(fb['message']) > 80 else fb['message'])
                    st.caption(f"Status: {fb['status'].replace('_', ' ').title()} | {fb['created_at']}")
                    if fb.get("admin_reply"):
                        st.info(f"💬 Admin: {fb['admin_reply']}")
                    st.markdown("---")
        else:
            st.info("No feedback submitted yet.")

        st.markdown("---")
        st.markdown("**Why feedback matters:**")
        st.markdown("""
        - 🐛 Bugs get fixed faster
        - ✨ New features shaped by your needs
        - 🔧 Workflow improvements based on real use
        - 👍 We celebrate what works!
        """)

def ocr_scanner_page():
    """OCR Scanner page for extracting claim form data"""
    st.markdown("<div class='main-header'>📄 OCR Scanner</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Upload claim forms for automatic text extraction</div>", unsafe_allow_html=True)

    col_refresh, _ = st.columns([1, 5])
    with col_refresh:
        if st.button("🔄 Refresh", use_container_width=True):
            st.session_state.ocr_results = {}
            st.rerun()

    if not OCR_AVAILABLE:
        st.warning("⚠️ OCR libraries not installed. Install with: pip install easyocr opencv-python-headless pdf2image")
    uploaded_file = st.file_uploader(
        "Upload Claim Form (JPG, PNG, PDF)",
        type=["jpg", "jpeg", "png", "pdf"],
        help="Upload a scanned or photographed claim form"
    )
    if uploaded_file:
        file_bytes = uploaded_file.getvalue()
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Uploaded Document")
            if uploaded_file.type == "application/pdf":
                st.info("PDF file uploaded. Text will be extracted.")
            else:
                try:
                    image = Image.open(io.BytesIO(file_bytes))
                    st.image(image, use_column_width=True)
                except Exception as e:
                    st.error(f"Cannot display image: {e}")
        with col2:
            st.subheader("Extracted Data")
            if st.button("🔍 Extract Text", use_container_width=True):
                with st.spinner("Processing document... This may take a moment."):
                    ocr = OCREngine()
                    if uploaded_file.type == "application/pdf":
                        result = ocr.extract_from_pdf(file_bytes)
                    else:
                        result = ocr.extract_from_image(file_bytes)
                    if result["success"]:
                        st.success("Text extracted successfully!")
                        parsed = ocr.parse_claim_form(result["text"])
                        st.session_state.ocr_results = {
                            "raw_text": result["text"],
                            "parsed": parsed
                        }

                        st.markdown("### 📋 Detected Fields")
                        field_display = {
                            "patient_id": "Patient ID",
                            "patient_name": "Patient Name",
                            "patient_phone": "Phone Number",
                            "service_date": "Service Date",
                            "facility_code": "Facility Code",
                            "doctor": "Attending Doctor",
                            "kmpdb": "KMPDB Number",
                            "diagnosis": "Diagnosis (ICD-10)",
                            "amount": "Billed Amount",
                        }

                        detected_any = False
                        for key, label in field_display.items():
                            if key in parsed and parsed[key]:
                                detected_any = True
                                st.write(f"✅ **{label}:** {parsed[key]}")

                        if not detected_any:
                            st.info("No structured fields detected. Raw text shown below for manual entry.")

                        if "detected_service_codes" in parsed and parsed["detected_service_codes"]:
                            st.markdown("### 🔍 Auto-Detected Service Codes")
                            for code in parsed["detected_service_codes"]:
                                st.write(f"- `{code}`")

                        if "document_sections" in parsed:
                            st.markdown("### 📑 Document Sections Analysis")
                            sections = parsed["document_sections"]
                            for section, info in sections.items():
                                icon = "✅" if info["found"] else "❌"
                                st.write(f"{icon} **{section.replace('_', ' ').title()}**")
                                if info["fields"]:
                                    for field in info["fields"][:3]:
                                        st.caption(f"  - {field}")

                        if "missing_fields" in parsed and parsed["missing_fields"]:
                            st.markdown("### ⚠️ Potentially Missing Fields")
                            st.write("These fields were not detected in the document:")
                            for field in parsed["missing_fields"]:
                                st.write(f"- {field}")

                        with st.expander("View Raw Extracted Text"):
                            st.text_area("Raw Text", result["text"], height=200)
                    else:
                        st.error(f"Extraction failed: {result.get('error', 'Unknown error')}")
                        if result.get("text"):
                            st.text_area("Partial Text", result["text"], height=200)
    st.markdown("---")
    st.info("Tip: For best results, ensure the document is well-lit, in focus, and all text is clearly visible. Handwritten forms may have lower accuracy.")


# ============================================================
# FORM BUILDER HELPERS
# ============================================================

def get_default_form_config():
    """Return the default claim form field configuration"""
    return [
        {"id": "patient_id", "label": "Patient ID (8 digits)", "type": "text", "required": True, "placeholder": "12345678", "validation": "digits_8"},
        {"id": "patient_name", "label": "Patient Full Name", "type": "text", "required": True, "placeholder": "John Doe"},
        {"id": "patient_phone", "label": "Patient Phone", "type": "text", "required": False, "placeholder": "0712345678"},
        {"id": "service_date", "label": "Service Date", "type": "date", "required": True},
        {"id": "diagnosis_code", "label": "Primary Diagnosis (ICD-10)", "type": "select", "required": True},
        {"id": "service_type", "label": "Service Type", "type": "select", "required": True, "options": ["outpatient", "inpatient", "maternity", "surgery", "lab", "pharmacy", "imaging", "dental"]},
        {"id": "facility_code", "label": "Facility Code", "type": "text", "required": True, "placeholder": "KES-XXX-1234"},
        {"id": "attending_doctor", "label": "Attending Doctor", "type": "text", "required": True, "placeholder": "Dr. Smith"},
        {"id": "doctor_kmpdb", "label": "Doctor KMPDB Number", "type": "text", "required": True, "placeholder": "123456", "validation": "digits_6"},
        {"id": "billed_amount", "label": "Total Billed Amount (KES)", "type": "number", "required": True, "min": 0, "step": 100},
        {"id": "patient_signed", "label": "Patient Signature / Consent Obtained", "type": "checkbox", "required": True},
        {"id": "doctor_signed", "label": "Doctor Signature on Claim Form", "type": "checkbox", "required": True},
    ]

def get_available_form_fields():
    """Return all available fields that can be added to a custom form"""
    return [
        {"id": "patient_id", "label": "Patient ID", "type": "text", "description": "National ID number"},
        {"id": "patient_name", "label": "Patient Name", "type": "text", "description": "Full name as on ID"},
        {"id": "patient_phone", "label": "Patient Phone", "type": "text", "description": "Contact number"},
        {"id": "patient_email", "label": "Patient Email", "type": "text", "description": "Email address"},
        {"id": "patient_dob", "label": "Date of Birth", "type": "date", "description": "Patient DOB"},
        {"id": "patient_gender", "label": "Gender", "type": "select", "description": "Male/Female/Other", "options": ["Male", "Female", "Other"]},
        {"id": "service_date", "label": "Service Date", "type": "date", "description": "Date of service"},
        {"id": "admission_date", "label": "Admission Date", "type": "date", "description": "For inpatient claims"},
        {"id": "discharge_date", "label": "Discharge Date", "type": "date", "description": "For inpatient claims"},
        {"id": "diagnosis_code", "label": "Primary Diagnosis (ICD-10)", "type": "select", "description": "ICD-10 code"},
        {"id": "secondary_diagnosis", "label": "Secondary Diagnosis", "type": "text", "description": "Additional diagnosis"},
        {"id": "service_type", "label": "Service Type", "type": "select", "description": "Category of service"},
        {"id": "facility_code", "label": "Facility Code", "type": "text", "description": "SHA facility code"},
        {"id": "ward_name", "label": "Ward Name", "type": "text", "description": "For inpatient"},
        {"id": "bed_number", "label": "Bed Number", "type": "text", "description": "For inpatient"},
        {"id": "attending_doctor", "label": "Attending Doctor", "type": "text", "description": "Doctor name"},
        {"id": "doctor_kmpdb", "label": "Doctor KMPDB", "type": "text", "description": "6-digit license"},
        {"id": "referring_doctor", "label": "Referring Doctor", "type": "text", "description": "If referred"},
        {"id": "billed_amount", "label": "Billed Amount (KES)", "type": "number", "description": "Total amount"},
        {"id": "patient_signed", "label": "Patient Consent", "type": "checkbox", "description": "Signature/checkbox"},
        {"id": "doctor_signed", "label": "Doctor Signature", "type": "checkbox", "description": "Signature/checkbox"},
        {"id": "next_of_kin_name", "label": "Next of Kin Name", "type": "text", "description": "Emergency contact"},
        {"id": "next_of_kin_phone", "label": "Next of Kin Phone", "type": "text", "description": "Emergency contact number"},
        {"id": "insurance_card_no", "label": "Insurance Card No", "type": "text", "description": "SHA card number"},
        {"id": "scheme_name", "label": "Scheme Name", "type": "text", "description": "Insurance scheme"},
        {"id": "claim_notes", "label": "Claim Notes", "type": "textarea", "description": "Additional notes"},
    ]

def get_hospital_form_template(hospital_name):
    """Get the active form template for a hospital, or default"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT template_config FROM form_templates WHERE hospital_name = ? AND is_active = 1 ORDER BY updated_at DESC LIMIT 1",
        (hospital_name,)
    )
    result = cursor.fetchone()
    conn.close()
    if result:
        return safe_parse(result["template_config"], [])
    return get_default_form_config()

def save_form_template(hospital_name, template_name, config_dict):
    """Save or update a form template and auto-activate it"""
    conn = get_db_connection()
    cursor = conn.cursor()
    config_json = json.dumps(config_dict)
    # Deactivate all other templates for this hospital
    cursor.execute("UPDATE form_templates SET is_active = 0 WHERE hospital_name = ?", (hospital_name,))
    cursor.execute("""
        INSERT INTO form_templates (hospital_name, template_name, template_config, is_active, updated_at)
        VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)
        ON CONFLICT(hospital_name, template_name) DO UPDATE SET
            template_config = excluded.template_config,
            updated_at = CURRENT_TIMESTAMP,
            is_active = 1
    """, (hospital_name, template_name, config_json))
    conn.commit()
    conn.close()

def get_all_form_templates(hospital_name):
    """Get all templates for a hospital"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT * FROM form_templates WHERE hospital_name = ? ORDER BY updated_at DESC",
        (hospital_name,)
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows

def set_active_template(hospital_name, template_id):
    """Set a template as active, deactivate others"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE form_templates SET is_active = 0 WHERE hospital_name = ?", (hospital_name,))
    cursor.execute("UPDATE form_templates SET is_active = 1 WHERE template_id = ? AND hospital_name = ?", (template_id, hospital_name))
    conn.commit()
    conn.close()

def delete_form_template(template_id, hospital_name):
    """Delete a form template"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM form_templates WHERE template_id = ? AND hospital_name = ?", (template_id, hospital_name))
    conn.commit()
    conn.close()

# ============================================================
# FEEDBACK HELPERS
# ============================================================

def submit_feedback(hospital_name, user_name, category, severity, page_or_feature, message):
    """Submit user feedback"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO feedback (hospital_name, user_name, category, severity, page_or_feature, message)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (hospital_name, user_name, category, severity, page_or_feature, message))
    conn.commit()
    conn.close()

def get_feedback(filter_status=None, filter_category=None, filter_hospital=None, limit=100):
    """Get feedback with optional filters"""
    conn = get_db_connection()
    cursor = conn.cursor()
    query = "SELECT * FROM feedback WHERE 1=1"
    params = []
    if filter_status:
        query += " AND status = ?"
        params.append(filter_status)
    if filter_category:
        query += " AND category = ?"
        params.append(filter_category)
    if filter_hospital:
        query += " AND hospital_name = ?"
        params.append(filter_hospital)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    cursor.execute(query, params)
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows

def get_feedback_stats():
    """Get feedback statistics for admin dashboard"""
    conn = get_db_connection()
    cursor = conn.cursor()
    stats = {}
    cursor.execute("SELECT COUNT(*) FROM feedback")
    stats["total"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM feedback WHERE status = 'new'")
    stats["new"] = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM feedback WHERE status = 'resolved'")
    stats["resolved"] = cursor.fetchone()[0]
    cursor.execute("SELECT category, COUNT(*) FROM feedback GROUP BY category")
    stats["by_category"] = {row[0]: row[1] for row in cursor.fetchall()}
    cursor.execute("SELECT severity, COUNT(*) FROM feedback GROUP BY severity")
    stats["by_severity"] = {row[0]: row[1] for row in cursor.fetchall()}
    conn.close()
    return stats

def update_feedback_status(feedback_id, status, admin_reply=None):
    """Update feedback status and add admin reply"""
    conn = get_db_connection()
    cursor = conn.cursor()
    if admin_reply:
        cursor.execute("""
            UPDATE feedback SET status = ?, admin_reply = ?, admin_replied_at = CURRENT_TIMESTAMP
            WHERE feedback_id = ?
        """, (status, admin_reply, feedback_id))
    else:
        cursor.execute("UPDATE feedback SET status = ? WHERE feedback_id = ?", (status, feedback_id))
    conn.commit()
    conn.close()

def get_service_categories(service_codes):
    """Get unique categories for selected service codes"""
    if not service_codes:
        return []
    conn = get_db_connection()
    cursor = conn.cursor()
    categories = set()
    for code in service_codes:
        cursor.execute("SELECT category FROM sha_tariff WHERE service_code = ?", (code,))
        result = cursor.fetchone()
        if result:
            categories.add(result["category"])
    conn.close()
    return list(categories)

def get_required_documents_for_categories(categories, hospital_name):
    """Get required documents for given service categories"""
    if not categories:
        return []
    conn = get_db_connection()
    cursor = conn.cursor()
    documents = []
    seen = set()
    for cat in categories:
        cursor.execute(
            "SELECT required_documents FROM document_templates WHERE service_type = ? AND (hospital_name = ? OR hospital_name = 'SYSTEM')",
            (cat, hospital_name)
        )
        result = cursor.fetchone()
        if result:
            docs = safe_parse(result["required_documents"], [])
            for doc in docs:
                if doc not in seen:
                    seen.add(doc)
                    documents.append({"category": cat, "document_name": doc})
    conn.close()
    return documents

def save_claim_documents(claim_id, uploaded_documents):
    """Save uploaded document files and record metadata"""
    if not uploaded_documents:
        return 0
    saved = 0
    conn = get_db_connection()
    cursor = conn.cursor()
    upload_dir = Path("uploads") / f"claim_{claim_id}"
    upload_dir.mkdir(parents=True, exist_ok=True)

    for doc_name, uploaded_file in uploaded_documents.items():
        if uploaded_file is not None:
            safe_name = re.sub(r'[^\w\.\-]', '_', uploaded_file.name)
            file_path = upload_dir / f"{doc_name.replace(' ', '_')}_{safe_name}"
            with open(file_path, "wb") as f:
                f.write(uploaded_file.getbuffer())
            cursor.execute(
                "INSERT INTO claim_documents (claim_id, document_type, file_name, file_path, uploaded_at) VALUES (?, ?, ?, ?, ?)",
                (claim_id, doc_name, uploaded_file.name, str(file_path), datetime.now().isoformat())
            )
            saved += 1
    conn.commit()
    conn.close()
    return saved

def get_claim_documents(claim_id):
    """Get documents attached to a claim"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM claim_documents WHERE claim_id = ?", (claim_id,))
    docs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return docs

def claim_validator_page():
    """Main claim validation page with dynamic form rendering from templates"""
    st.markdown("<div class='main-header'>✅ Claim Validator</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Validate claims before SHA submission</div>", unsafe_allow_html=True)
    hospital_name = st.session_state.user["hospital_name"]
    ocr_data = st.session_state.get("ocr_results", {}).get("parsed", {})

    # Get hospital's form template (custom or default)
    template = get_hospital_form_template(hospital_name)
    default_template = get_default_form_config()
    is_custom = json.dumps(template, sort_keys=True) != json.dumps(default_template, sort_keys=True)
    if is_custom:
        st.info("🎨 Using your hospital's custom claim form")

    # === REFRESH BUTTON (outside form) ===
    col_refresh, _ = st.columns([1, 5])
    with col_refresh:
        if st.button("🔄 Refresh", use_container_width=True):
            st.session_state.form_key += 1
            st.session_state.validation_results = {}
            st.session_state.ocr_results = {}
            st.rerun()

    # === SERVICE CODE SELECTION WITH QUANTITIES (OUTSIDE form) ===
    st.subheader("1. Select Services & Quantities")
    st.caption("Add each service and enter quantity (days, units, visits). System auto-calculates expected total.")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT service_code, description, category, outpatient_limit, inpatient_limit FROM sha_tariff ORDER BY category, service_code")
    services = cursor.fetchall()
    conn.close()

    # Build service lookup dict
    service_lookup = {s['service_code']: dict(s) for s in services}

    # Initialize session state for service lines
    svc_key = f"service_lines_{st.session_state.form_key}"
    if svc_key not in st.session_state:
        st.session_state[svc_key] = []

    # Add detected OCR services as default lines
    if not st.session_state[svc_key] and "detected_service_codes" in ocr_data and ocr_data["detected_service_codes"]:
        for code in ocr_data["detected_service_codes"]:
            if code in service_lookup:
                st.session_state[svc_key].append({"code": code, "qty": 1})

    # Service selector to add new lines
    service_options = [f"{s['service_code']} - {s['description']} ({s['category']})" for s in services]
    service_map = {opt: s['service_code'] for opt, s in zip(service_options, services)}

    col_svc, col_add = st.columns([4, 1])
    with col_svc:
        selected_svc = st.selectbox("Select Service to Add", options=[""] + service_options, key=f"svc_add_{st.session_state.form_key}")
    with col_add:
        st.markdown("<br>", unsafe_allow_html=True)
        add_clicked = st.button("➕ Add Service", key=f"btn_add_svc_{st.session_state.form_key}")
        if add_clicked and selected_svc:
            code = service_map[selected_svc]
            if not any(line["code"] == code for line in st.session_state[svc_key]):
                st.session_state[svc_key].append({"code": code, "qty": 1})
                st.rerun()
            else:
                st.warning("Service already added. Adjust quantity below.")

    # Display service lines table
    service_codes = []
    service_quantities = {}
    expected_total = 0.0

    if st.session_state[svc_key]:
        st.markdown("**Your Services:**")
        updated_lines = []
        for i, line in enumerate(st.session_state[svc_key]):
            svc = service_lookup.get(line["code"], {})
            svc_name = svc.get("description", line["code"])
            unit_price = float(svc.get("outpatient_limit") or svc.get("inpatient_limit") or 0)
            category = svc.get("category", "unknown")

            cols = st.columns([3, 2, 2, 2, 1])
            with cols[0]:
                st.write(f"**{line['code']}**")
                st.caption(f"{svc_name} ({category})")
            with cols[1]:
                qty_key = f"qty_{i}_{st.session_state.form_key}"
                new_qty = st.number_input(
                    "Qty", min_value=1.0, value=float(line.get("qty", 1)), step=1.0,
                    key=qty_key, label_visibility="collapsed"
                )
            with cols[2]:
                st.write(f"KES {unit_price:,.2f}")
                st.caption("Unit price")
            with cols[3]:
                line_total = new_qty * unit_price
                st.write(f"**KES {line_total:,.2f}**")
            with cols[4]:
                del_clicked = st.button("🗑️", key=f"del_svc_{i}_{st.session_state.form_key}")
                if del_clicked:
                    st.session_state[svc_key].pop(i)
                    st.rerun()

            updated_lines.append({"code": line["code"], "qty": int(new_qty)})
            service_codes.append(line["code"])
            service_quantities[line["code"]] = int(new_qty)
            expected_total += line_total

        st.session_state[svc_key] = updated_lines

        # Show expected total
        st.markdown("---")
        col_exp1, col_exp2 = st.columns([3, 2])
        with col_exp1:
            st.markdown(f"**Expected Total (Auto-calculated):** KES {expected_total:,.2f}")
            st.caption("Based on SHA tariff unit prices × quantities")
        with col_exp2:
            st.info(f"{len(service_codes)} service(s) | {sum(service_quantities.values())} total units")
    else:
        st.info("👆 Select services above to add them to the claim")

    # Store for validation
    st.session_state["expected_total"] = expected_total
    st.session_state["service_quantities"] = service_quantities

    # === DYNAMIC DOCUMENT UPLOADERS ===
    uploaded_documents = {}
    if service_codes:
        categories = get_service_categories(service_codes)
        if categories:
            st.success(f"Detected service categories: {', '.join(categories)}")
            required_docs = get_required_documents_for_categories(categories, hospital_name)

            if required_docs:
                st.subheader("📎 Required Documents")
                st.caption("Upload all required documents. Files accepted: PDF, JPG, PNG")

                docs_by_cat = {}
                for doc in required_docs:
                    cat = doc["category"]
                    if cat not in docs_by_cat:
                        docs_by_cat[cat] = []
                    docs_by_cat[cat].append(doc["document_name"])

                for category, docs in sorted(docs_by_cat.items()):
                    with st.expander(f"📁 {category.upper()} Documents", expanded=True):
                        for doc_name in docs:
                            uploaded_file = st.file_uploader(
                                f"**{doc_name}** *",
                                type=["pdf", "jpg", "jpeg", "png"],
                                key=f"doc_upload_{doc_name}_{category}_{st.session_state.form_key}",
                                help=f"Upload {doc_name} for {category} claim"
                            )
                            uploaded_documents[doc_name] = uploaded_file
                            if uploaded_file:
                                st.caption(f"✅ Selected: {uploaded_file.name} ({len(uploaded_file.getvalue())/1024:.1f} KB)")
            else:
                st.warning("No document templates found for selected categories. Add templates in Settings.")
    else:
        st.info("👆 Add services above to see required documents")

    # === THE FORM (dynamic based on template) ===
    st.markdown("---")
    form_key = f"claim_form_{st.session_state.form_key}"
    form_values = {}

    with st.form(form_key):
        st.subheader("2. Claim Information")

        # Render each field from template
        for field in template:
            fid = field["id"]
            label = field["label"] + (" *" if field.get("required") else "")
            widget_key = f"{fid}_{st.session_state.form_key}"

            # Get OCR default value
            ocr_value = ""
            if fid == "patient_id":
                ocr_value = ocr_data.get("patient_id", "")
            elif fid == "patient_name":
                ocr_value = ocr_data.get("patient_name", "")
            elif fid == "patient_phone":
                ocr_value = ocr_data.get("patient_phone", "")
            elif fid == "facility_code":
                ocr_value = ocr_data.get("facility_code", "")
            elif fid == "attending_doctor":
                ocr_value = ocr_data.get("doctor", "")
            elif fid == "doctor_kmpdb":
                ocr_value = ocr_data.get("kmpdb", "")
            elif fid == "billed_amount":
                ocr_value = ocr_data.get("amount", "")

            # Render based on type
            if field["type"] == "text":
                form_values[fid] = st.text_input(
                    label, value=ocr_value,
                    placeholder=field.get("placeholder", ""),
                    key=widget_key
                )
            elif field["type"] == "number":
                min_val = float(field.get("min", 0.0))
                step_val = float(field.get("step", 1.0))
                default_num = min_val
                if ocr_value:
                    try:
                        default_num = float(ocr_value)
                    except:
                        pass
                form_values[fid] = st.number_input(
                    label, min_value=min_val, step=step_val, value=default_num,
                    key=widget_key
                )
            elif field["type"] == "date":
                default_date = datetime.now().date()
                if ocr_value:
                    try:
                        default_date = datetime.strptime(ocr_value, "%Y-%m-%d").date()
                    except:
                        try:
                            default_date = datetime.strptime(ocr_value, "%d/%m/%Y").date()
                        except:
                            pass
                form_values[fid] = st.date_input(
                    label, value=default_date,
                    max_value=datetime.now().date(),
                    key=widget_key
                )
            elif field["type"] == "checkbox":
                form_values[fid] = st.checkbox(label, key=widget_key)
            elif field["type"] == "textarea":
                form_values[fid] = st.text_area(
                    label, value=ocr_value,
                    key=widget_key
                )
            elif field["type"] == "select":
                if fid == "diagnosis_code":
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    cursor.execute("SELECT code, description, category FROM icd10_codes ORDER BY category, code")
                    diagnoses = cursor.fetchall()
                    conn.close()
                    diag_options = [f"{d['code']} - {d['description']} ({d['category']})" for d in diagnoses]
                    diag_map = {opt: d['code'] for opt, d in zip(diag_options, diagnoses)}
                    default_diag = None
                    if ocr_value:
                        for opt in diag_options:
                            if ocr_value in opt:
                                default_diag = opt
                                break
                    all_options = [""] + diag_options
                    selected = st.selectbox(
                        label, options=all_options,
                        index=all_options.index(default_diag) if default_diag else 0,
                        key=widget_key
                    )
                    form_values[fid] = diag_map.get(selected, "")
                elif fid == "service_type":
                    type_options = field.get("options", ["outpatient", "inpatient", "maternity", "surgery", "lab", "pharmacy", "imaging", "dental"])
                    form_values[fid] = st.selectbox(label, options=type_options, key=widget_key)
                else:
                    options = field.get("options", ["Option 1", "Option 2"])
                    form_values[fid] = st.selectbox(label, options=options, key=widget_key)

        submitted = st.form_submit_button("🔍 Validate Claim", use_container_width=True)

    # Process submission
    if submitted:
        # Extract known fields for validation
        patient_id = str(form_values.get("patient_id", ""))
        patient_name = str(form_values.get("patient_name", ""))
        patient_phone = str(form_values.get("patient_phone", ""))
        service_date = form_values.get("service_date", datetime.now().date())
        diagnosis_code = str(form_values.get("diagnosis_code", ""))
        service_type = str(form_values.get("service_type", "outpatient"))
        facility_code = str(form_values.get("facility_code", ""))
        attending_doctor = str(form_values.get("attending_doctor", ""))
        doctor_kmpdb = str(form_values.get("doctor_kmpdb", ""))
        billed_amount = float(form_values.get("billed_amount", 0.0) or 0.0)
        patient_signed = bool(form_values.get("patient_signed", False))
        doctor_signed = bool(form_values.get("doctor_signed", False))

        # Collect custom fields (anything not in the known set)
        known_fields = {"patient_id", "patient_name", "patient_phone", "service_date",
                       "diagnosis_code", "service_type", "facility_code", "attending_doctor",
                       "doctor_kmpdb", "billed_amount", "patient_signed", "doctor_signed"}
        custom_data = {k: v for k, v in form_values.items() if k not in known_fields}

        expected_total = st.session_state.get("expected_total", 0.0)
        service_quantities = st.session_state.get("service_quantities", {})

        validator = ClaimValidator()
        validator.validate_patient_id(patient_id)
        validator.validate_patient_name(patient_name)
        validator.validate_patient_phone(patient_phone)
        validator.validate_service_date(service_date)
        validator.validate_facility_code(facility_code)
        validator.validate_doctor(attending_doctor, doctor_kmpdb)
        service_codes_data = validator.validate_service_codes(service_codes)
        diagnosis_data = validator.validate_diagnosis_code(diagnosis_code)
        validator.validate_billed_amount(billed_amount, service_codes_data, diagnosis_data, expected_total, service_quantities)
        validator.validate_signatures(patient_signed, doctor_signed)

        if uploaded_documents:
            for doc_name, file in uploaded_documents.items():
                if file is None:
                    validator.errors.append({
                        "field": "Documents",
                        "message": f"Missing required document: {doc_name} - Attach {doc_name} before submission",
                        "severity": "warning",
                        "points": 10
                    })
                    validator.score -= 10
        else:
            validator.errors.append({
                "field": "Documents",
                "message": "No documents uploaded - Attach all required documents before submission",
                "severity": "warning",
                "points": 10
            })
            validator.score -= 10

        validator.check_duplicate(patient_id, service_date, service_codes, hospital_name)
        validator.validate_code_diagnosis_match(service_codes_data, diagnosis_data)
        validator.score = max(0, validator.score)

        st.session_state.validation_results = {
            "errors": validator.errors,
            "warnings": validator.warnings,
            "score": validator.score,
            "score_color": validator.get_score_color(),
            "score_status": validator.get_score_status(),
            "claim_data": {
                "hospital_name": hospital_name,
                "patient_id": patient_id,
                "patient_name": patient_name,
                "patient_phone": patient_phone,
                "service_date": service_date.strftime("%Y-%m-%d") if isinstance(service_date, date) else service_date,
                "service_codes": service_codes,
                "service_quantities": service_quantities,
                "expected_total": expected_total,
                "diagnosis_code": diagnosis_code,
                "diagnosis_description": diagnosis_data["description"] if diagnosis_data else "",
                "attending_doctor": attending_doctor,
                "doctor_kmpdb": doctor_kmpdb,
                "facility_code": facility_code,
                "billed_amount": billed_amount,
                "documents": {k: (v.name if v else None) for k, v in uploaded_documents.items()},
                "signatures": {"patient": patient_signed, "doctor": doctor_signed},
                "custom_data": custom_data,
                "service_type": service_type,
            },
            "uploaded_documents": uploaded_documents
        }
        validator.close()
        st.rerun()

    # === VALIDATION RESULTS DISPLAY ===
    if st.session_state.validation_results:
        results = st.session_state.validation_results
        st.markdown("---")
        st.subheader("Validation Results")
        score_color = results["score_color"]
        score_class = f"score-{score_color}"
        st.markdown(f"""
        <div class="{score_class}">
            <h3 style="margin:0">Rejection Score: {results["score"]}%</h3>
            <p style="margin:0; font-weight:bold">{results["score_status"]}</p>
        </div>
        """, unsafe_allow_html=True)

        if results["errors"]:
            st.markdown("### ❌ Critical Errors (Must Fix)")
            for error in results["errors"]:
                st.markdown(f"""
                <div class="critical-error">
                    <strong>{error["field"]}:</strong> {error["message"]}<br>
                    <small>Penalty: -{error["points"]} points</small>
                </div>
                """, unsafe_allow_html=True)

        if results["warnings"]:
            st.markdown("### ⚠️ Warnings (Review Recommended)")
            for warning in results["warnings"]:
                st.markdown(f"""
                <div class="error-item">
                    <strong>{warning["field"]}:</strong> {warning["message"]}<br>
                    <small>Penalty: -{warning["points"]} points</small>
                </div>
                """, unsafe_allow_html=True)

        if not results["errors"] and not results["warnings"]:
            st.markdown("""
            <div class="success-item">
                <h4 style="margin:0">✅ All Checks Passed!</h4>
                <p>This claim appears ready for SHA submission.</p>
            </div>
            """, unsafe_allow_html=True)

        if results["claim_data"]["service_codes"]:
            st.markdown("### 💰 Tariff Comparison")
            conn = get_db_connection()
            cursor = conn.cursor()
            tariff_data = []
            for code in results["claim_data"]["service_codes"]:
                cursor.execute("SELECT * FROM sha_tariff WHERE service_code = ?", (code,))
                svc = cursor.fetchone()
                if svc:
                    limit = svc["outpatient_limit"] or svc["inpatient_limit"] or 0
                    tariff_data.append({
                        "Service": code,
                        "Description": svc["description"],
                        "SHA Limit": f"KES {limit:.2f}" if limit > 0 else "N/A",
                        "Category": svc["category"]
                    })
            conn.close()
            if tariff_data:
                df_tariff = pd.DataFrame(tariff_data)
                st.dataframe(df_tariff, use_container_width=True)

        if results.get("uploaded_documents"):
            st.markdown("### 📎 Attached Documents")
            for doc_name, file in results["uploaded_documents"].items():
                if file:
                    st.markdown(f"✅ **{doc_name}:** `{file.name}` ({len(file.getvalue())/1024:.1f} KB)")
                else:
                    st.markdown(f"❌ **{doc_name}:** Not uploaded")

        # Show custom fields if any
        custom_data = results["claim_data"].get("custom_data", {})
        if custom_data:
            st.markdown("### 📝 Additional Fields")
            for k, v in custom_data.items():
                st.write(f"**{k.replace('_', ' ').title()}:** {v}")

        # Generate Full Claim Report
        st.markdown("---")
        st.subheader("📄 Full Claim Report")
        st.markdown("Generate a professional, printable claim report with all details.")

        if st.button("📄 Generate & Preview Report", use_container_width=True):
            report_html = generate_claim_report_html(
                results["claim_data"],
                results,
                hospital_name
            )
            st.markdown("### Report Preview")
            st.components.v1.html(report_html, height=800, scrolling=True)

            patient_name_safe = results["claim_data"].get("patient_name", "Unknown").replace(" ", "_")
            st.download_button(
                "📥 Download Claim Report (HTML)",
                report_html,
                f"SHA_Claim_Report_{patient_name_safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html",
                "text/html",
                use_container_width=True
            )

        st.markdown("---")
        col_save, col_clear = st.columns(2)
        with col_save:
            if st.button("💾 Save Claim to Database", use_container_width=True):
                claim_data = results["claim_data"].copy()
                claim_data["rejection_score"] = results["score"]
                claim_data["errors_found"] = results["errors"] + results["warnings"]
                claim_data["status"] = "pending" if results["score"] >= 90 else "rejected"
                claim_id = save_claim(claim_data)

                docs_saved = 0
                if results.get("uploaded_documents"):
                    docs_saved = save_claim_documents(claim_id, results["uploaded_documents"])

                log_action("SAVE_CLAIM", hospital_name, f"Claim ID: {claim_id}, Docs: {docs_saved}")
                st.success(f"Claim saved! ID: {claim_id} | Documents: {docs_saved} attached")
                st.session_state.form_key += 1
                st.session_state.validation_results = {}
                st.session_state.ocr_results = {}
                st.rerun()
        with col_clear:
            if st.button("🔄 Clear & New Claim", use_container_width=True):
                st.session_state.form_key += 1
                st.session_state.validation_results = {}
                st.session_state.ocr_results = {}
                st.rerun()


def admin_panel():
    """Admin dashboard with full system control"""
    st.markdown("<div class='main-header'>🔐 Admin Panel</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>System Administration & Analytics</div>", unsafe_allow_html=True)

    col_refresh, _ = st.columns([1, 5])
    with col_refresh:
        if st.button("🔄 Refresh", use_container_width=True):
            st.session_state.refresh_trigger += 1
            st.rerun()

    stats = get_system_stats()
    col1, col2, col3, col4, col5, col6 = st.columns(6)
    with col1:
        st.metric("Active Hospitals", stats["active_hospitals"])
    with col2:
        st.metric("Total Claims", stats["total_claims"])
    with col3:
        st.metric("Approved", stats["approved_claims"])
    with col4:
        st.metric("Rejected", stats["rejected_claims"])
    with col5:
        st.metric("Avg Score", f"{stats['avg_score']:.1f}%")
    with col6:
        st.metric("Tariff Codes", stats["total_tariffs"])
    st.markdown("---")
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "🏥 Hospitals", "📋 All Claims", "📊 Analytics", "📜 System Logs", "⚙️ Settings"
    ])
    with tab1:
        st.subheader("Hospital Management")
        df_hospitals = get_all_hospitals()
        if len(df_hospitals) > 0:
            df_hospitals = df_hospitals[df_hospitals["hospital_name"] != "ADMIN"].copy()
            for _, row in df_hospitals.iterrows():
                with st.container():
                    col_a, col_b, col_c, col_d = st.columns([3, 2, 2, 2])
                    with col_a:
                        st.write(f"**{row['hospital_name']}**")
                        st.caption(f"County: {row['county']} | Registered: {row['registration_date']}")
                    with col_b:
                        status_color = "🟢" if row["status"] == "active" else "🔴"
                        st.write(f"{status_color} {row['status'].upper()}")
                    with col_c:
                        conn = get_db_connection()
                        cursor = conn.cursor()
                        cursor.execute("SELECT COUNT(*) FROM claims WHERE hospital_name = ?", (row["hospital_name"],))
                        claim_count = cursor.fetchone()[0]
                        conn.close()
                        st.write(f"📋 {claim_count} claims")
                    with col_d:
                        if row["status"] == "active":
                            if st.button(f"Ban", key=f"ban_{row['hospital_name']}"):
                                conn = get_db_connection()
                                cursor = conn.cursor()
                                cursor.execute("UPDATE hospitals SET status = 'banned' WHERE hospital_name = ?", (row["hospital_name"],))
                                conn.commit()
                                conn.close()
                                log_action("BAN_HOSPITAL", row["hospital_name"])
                                st.success(f"Banned {row['hospital_name']}")
                                st.rerun()
                        else:
                            if st.button(f"Unban", key=f"unban_{row['hospital_name']}"):
                                conn = get_db_connection()
                                cursor = conn.cursor()
                                cursor.execute("UPDATE hospitals SET status = 'active' WHERE hospital_name = ?", (row["hospital_name"],))
                                conn.commit()
                                conn.close()
                                log_action("UNBAN_HOSPITAL", row["hospital_name"])
                                st.success(f"Unbanned {row['hospital_name']}")
                                st.rerun()
                    st.markdown("---")
            csv = df_hospitals.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export Hospitals", csv, "hospitals.csv", "text/csv")
        else:
            st.info("No hospitals registered yet.")
    with tab2:
        st.subheader("All Claims")
        conn = get_db_connection()
        df_all = pd.read_sql_query("SELECT * FROM claims ORDER BY timestamp DESC", conn)
        conn.close()
        if len(df_all) > 0:
            col_f1, col_f2, col_f3 = st.columns(3)
            with col_f1:
                filter_hospital = st.selectbox("Filter by Hospital", ["All"] + list(df_all["hospital_name"].unique()))
            with col_f2:
                filter_status = st.selectbox("Filter by Status", ["All", "pending", "approved", "rejected"])
            with col_f3:
                filter_score = st.slider("Min Score", 0, 100, 0)
            df_filtered = df_all.copy()
            if filter_hospital != "All":
                df_filtered = df_filtered[df_filtered["hospital_name"] == filter_hospital]
            if filter_status != "All":
                df_filtered = df_filtered[df_filtered["status"] == filter_status]
            df_filtered = df_filtered[df_filtered["rejection_score"].fillna(0) >= filter_score]
            st.write(f"Showing {len(df_filtered)} claims")
            st.dataframe(df_filtered, use_container_width=True)
            csv = df_filtered.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export Filtered Claims", csv, "claims_export.csv", "text/csv")
        else:
            st.info("No claims in the system yet.")
    with tab3:
        st.subheader("System Analytics")
        conn = get_db_connection()
        df_claims = pd.read_sql_query("SELECT * FROM claims", conn)
        conn.close()
        if len(df_claims) > 0:
            df_claims["timestamp"] = pd.to_datetime(df_claims["timestamp"])
            daily = df_claims.groupby(df_claims["timestamp"].dt.date).size().reset_index()
            daily.columns = ["Date", "Claims"]
            fig1 = px.line(daily, x="Date", y="Claims", title="Claims Per Day")
            st.plotly_chart(fig1, use_container_width=True)
            df_claims["date"] = df_claims["timestamp"].dt.date
            daily_stats = df_claims.groupby("date").agg({
                "claim_id": "count",
                "rejection_score": "mean"
            }).reset_index()
            daily_stats.columns = ["Date", "Claim Count", "Avg Score"]
            fig2 = px.line(daily_stats, x="Date", y=["Claim Count", "Avg Score"],
                         title="Claims Volume vs Average Score")
            st.plotly_chart(fig2, use_container_width=True)
            hosp_perf = df_claims.groupby("hospital_name").agg({
                "claim_id": "count",
                "rejection_score": "mean"
            }).reset_index()
            hosp_perf.columns = ["Hospital", "Claims", "Avg Score"]
            hosp_perf = hosp_perf.sort_values("Avg Score", ascending=True)
            fig3 = px.bar(hosp_perf, x="Hospital", y="Avg Score",
                        title="Average Rejection Score by Hospital (Lower = More Errors)")
            st.plotly_chart(fig3, use_container_width=True)
            all_errors = []
            for _, row in df_claims.iterrows():
                if row["errors_found"]:
                    try:
                        errors = safe_parse(row["errors_found"], [])
                        if isinstance(errors, list):
                            for err in errors:
                                if isinstance(err, dict):
                                    all_errors.append(err.get("field", "Unknown"))
                    except:
                        pass
            if all_errors:
                error_df = pd.Series(all_errors).value_counts().head(10).reset_index()
                error_df.columns = ["Error Type", "Count"]
                fig4 = px.bar(error_df, x="Error Type", y="Count", title="Most Common Errors System-Wide")
                st.plotly_chart(fig4, use_container_width=True)
        else:
            st.info("No claims data available for analytics yet.")
    with tab4:
        st.subheader("System Logs")
        conn = get_db_connection()
        df_logs = pd.read_sql_query("SELECT * FROM system_logs ORDER BY timestamp DESC LIMIT 500", conn)
        conn.close()
        if len(df_logs) > 0:
            st.dataframe(df_logs, use_container_width=True)
            csv = df_logs.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Export Logs", csv, "system_logs.csv", "text/csv")
        else:
            st.info("No system logs yet.")
    with tab5:
        st.subheader("System Settings")
        st.markdown("**Database Management**")
        if st.button("🗑️ Clear All Claims (DANGER)", type="secondary"):
            confirm = st.checkbox("I understand this will delete all claims permanently")
            if confirm:
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute("DELETE FROM claims")
                conn.commit()
                conn.close()
                log_action("CLEAR_ALL_CLAIMS", "ADMIN")
                st.success("All claims cleared")
                st.rerun()
        st.markdown("---")
        st.markdown("**Add New Hospital**")
        with st.form("add_hospital"):
            new_name = st.text_input("Hospital Name")
            new_pass = st.text_input("Password", type="password")
            new_county = st.text_input("County")
            new_email = st.text_input("Email")
            new_phone = st.text_input("Phone")
            add_submitted = st.form_submit_button("Add Hospital")
            if add_submitted:
                if new_name and new_pass and new_county:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    try:
                        password_hash = hash_password(new_pass)
                        cursor.execute("""
                            INSERT INTO hospitals (hospital_name, password_hash, county, contact_email, contact_phone, status)
                            VALUES (?, ?, ?, ?, ?, ?)
                        """, (new_name, password_hash, new_county, new_email, new_phone, "active"))
                        conn.commit()
                        st.success(f"Hospital {new_name} added successfully!")
                        log_action("ADD_HOSPITAL", "ADMIN", new_name)
                    except sqlite3.IntegrityError:
                        st.error("Hospital name already exists")
                    finally:
                        conn.close()
                else:
                    st.error("Hospital name, password, and county are required")


def admin_feedback_panel():
    """Admin panel for viewing and managing user feedback"""
    st.markdown("<div class='main-header'>💬 User Feedback Management</div>", unsafe_allow_html=True)
    st.markdown("<div class='sub-header'>Review, respond to, and track user feedback</div>", unsafe_allow_html=True)

    # Stats cards
    stats = get_feedback_stats()
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Feedback", stats["total"])
    with col2:
        st.metric("New", stats["new"])
    with col3:
        st.metric("Resolved", stats["resolved"])
    with col4:
        st.metric("Pending", stats["total"] - stats["resolved"])

    st.markdown("---")

    # Filters
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        filter_status = st.selectbox("Filter by Status", ["All", "new", "acknowledged", "in_progress", "resolved", "closed"])
    with col_f2:
        filter_category = st.selectbox("Filter by Category", ["All", "bug", "feature_request", "improvement", "praise", "other"])
    with col_f3:
        filter_hospital = st.selectbox("Filter by Hospital", ["All"] + [h["hospital_name"] for h in get_all_hospitals().to_dict('records') if h["hospital_name"] != "ADMIN"])

    f_status = None if filter_status == "All" else filter_status
    f_category = None if filter_category == "All" else filter_category
    f_hospital = None if filter_hospital == "All" else filter_hospital

    feedback_items = get_feedback(f_status, f_category, f_hospital, limit=200)

    st.markdown(f"**Showing {len(feedback_items)} feedback items**")

    if feedback_items:
        for fb in feedback_items:
            severity_color = {
                "low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"
            }.get(fb["severity"], "⚪")

            status_color = {
                "new": "🔵", "acknowledged": "🟡",
                "in_progress": "🟠", "resolved": "🟢", "closed": "⚪"
            }.get(fb["status"], "⚪")

            with st.expander(f"{severity_color} [{fb['category'].replace('_', ' ').title()}] {fb['page_or_feature']} - {fb['hospital_name']} ({status_color} {fb['status'].replace('_', ' ').title()})"):
                col_a, col_b = st.columns([3, 1])
                with col_a:
                    st.write(f"**From:** {fb['hospital_name']} | {fb.get('user_name', 'N/A')}")
                    st.write(f"**Severity:** {fb['severity'].upper()}")
                    st.write(f"**Submitted:** {fb['created_at']}")
                    st.markdown("---")
                    st.write(f"**Message:**")
                    st.info(fb["message"])
                with col_b:
                    new_status = st.selectbox(
                        "Update Status",
                        ["new", "acknowledged", "in_progress", "resolved", "closed"],
                        index=["new", "acknowledged", "in_progress", "resolved", "closed"].index(fb["status"]),
                        key=f"status_{fb['feedback_id']}"
                    )
                    admin_reply = st.text_area(
                        "Admin Reply",
                        value=fb.get("admin_reply", ""),
                        key=f"reply_{fb['feedback_id']}",
                        height=100
                    )
                    if st.button("💾 Update", key=f"upd_{fb['feedback_id']}", use_container_width=True):
                        update_feedback_status(fb["feedback_id"], new_status, admin_reply if admin_reply else None)
                        st.success("Updated!")
                        log_action("UPDATE_FEEDBACK", "ADMIN", f"Feedback #{fb['feedback_id']} -> {new_status}")
                        st.rerun()

                if fb.get("admin_reply"):
                    st.markdown("---")
                    st.success(f"💬 **Admin Reply ({fb.get('admin_replied_at', 'N/A')}):** {fb['admin_reply']}")
    else:
        st.info("No feedback matching your filters.")

    st.markdown("---")
    st.subheader("Feedback Analytics")

    col_c1, col_c2 = st.columns(2)
    with col_c1:
        if stats["by_category"]:
            cat_df = pd.DataFrame(list(stats["by_category"].items()), columns=["Category", "Count"])
            fig = px.pie(cat_df, values="Count", names="Category", title="Feedback by Category")
            st.plotly_chart(fig, use_container_width=True)
    with col_c2:
        if stats["by_severity"]:
            sev_df = pd.DataFrame(list(stats["by_severity"].items()), columns=["Severity", "Count"])
            fig = px.bar(sev_df, x="Severity", y="Count", title="Feedback by Severity", color="Severity")
            st.plotly_chart(fig, use_container_width=True)

def sidebar_navigation():
    """Sidebar navigation for authenticated users"""
    with st.sidebar:
        st.markdown("## 🏥 SHA Claim Guard")
        st.markdown("---")
        if st.session_state.is_admin:
            st.markdown("**Admin Mode**")
            if st.button("📊 Admin Dashboard", use_container_width=True):
                st.session_state.current_page = "admin"
                st.rerun()
            if st.button("💬 User Feedback", use_container_width=True):
                st.session_state.current_page = "admin_feedback"
                st.rerun()
        else:
            user = st.session_state.user
            st.markdown(f"**{user['hospital_name']}**")
            st.caption(f"County: {user['county']}")
            if st.button("🏠 Dashboard", use_container_width=True):
                st.session_state.current_page = "dashboard"
                st.rerun()
            if st.button("📄 OCR Scanner", use_container_width=True):
                st.session_state.current_page = "ocr"
                st.rerun()
            if st.button("✅ Claim Validator", use_container_width=True):
                st.session_state.current_page = "validator"
                st.rerun()
            if st.button("🎨 Form Builder", use_container_width=True):
                st.session_state.current_page = "form_builder"
                st.rerun()
            if st.button("💬 Feedback", use_container_width=True):
                st.session_state.current_page = "feedback"
                st.rerun()
        st.markdown("---")
        if st.button("🚪 Logout", use_container_width=True):
            log_action("LOGOUT", st.session_state.user["hospital_name"])
            st.session_state.authenticated = False
            st.session_state.user = None
            st.session_state.is_admin = False
            st.session_state.current_page = "dashboard"
            st.rerun()
        st.markdown("---")
        st.markdown("""
        <div style="font-size: 0.85rem; color: #6c757d; padding: 1rem; background-color: #f8f9fa; border-radius: 5px; margin-top: 1rem;">
            <strong>SHA Claim Guard v1.0</strong><br>
            Kenya Social Health Authority<br>
            Claim Pre-Validation System<br><br>
            <small>Offline-capable validation using published SHA rules</small>
        </div>
        """, unsafe_allow_html=True)

# ============================================================
# MAIN APPLICATION
# ============================================================
def main():
    """Main application entry point"""
    if not st.session_state.authenticated:
        login_page()
    else:
        sidebar_navigation()
        if st.session_state.is_admin:
            if st.session_state.current_page == "admin_feedback":
                admin_feedback_panel()
            else:
                admin_panel()
        else:
            if st.session_state.current_page == "dashboard":
                hospital_dashboard()
            elif st.session_state.current_page == "ocr":
                ocr_scanner_page()
            elif st.session_state.current_page == "validator":
                claim_validator_page()
            elif st.session_state.current_page == "form_builder":
                form_builder_page()
            elif st.session_state.current_page == "feedback":
                feedback_page()
            else:
                hospital_dashboard()

if __name__ == "__main__":
    main()
