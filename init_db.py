"""
SHA Claim Guard - Database Initialization
Creates all required tables with proper schema
"""

import sqlite3
import bcrypt
from datetime import datetime

DB_PATH = "sha_claims.db"

def init_database():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Hospitals table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS hospitals (
            hospital_id INTEGER PRIMARY KEY AUTOINCREMENT,
            hospital_name TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            county TEXT,
            contact_email TEXT,
            contact_phone TEXT,
            registration_date DATE DEFAULT CURRENT_DATE,
            status TEXT DEFAULT 'active' CHECK(status IN ('active', 'banned', 'suspended'))
        )
    """)

    # SHA Tariff table - MATCHING load_tariffs.py schema
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sha_tariff (
            tariff_id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_code TEXT UNIQUE NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            outpatient_limit REAL,
            inpatient_limit REAL,
            copay_percent REAL DEFAULT 0,
            requires_preauth INTEGER DEFAULT 0,
            valid_from_date DATE,
            valid_until_date DATE,
            created_by TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ICD-10 codes table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS icd10_codes (
            icd_id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            description TEXT NOT NULL,
            category TEXT,
            common_service_codes TEXT,
            created_by TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Claims table - WITH patient_phone column
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS claims (
            claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
            hospital_name TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            patient_name TEXT NOT NULL,
            patient_phone TEXT,
            service_date DATE NOT NULL,
            service_codes TEXT NOT NULL,
            diagnosis_code TEXT,
            diagnosis_description TEXT,
            attending_doctor TEXT,
            doctor_kmpdb TEXT,
            facility_code TEXT,
            billed_amount REAL NOT NULL,
            rejection_score REAL,
            errors_found TEXT,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            documents TEXT,
            signatures TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Claim documents table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS claim_documents (
            doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id INTEGER NOT NULL,
            document_type TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
        )
    """)

    # Document templates table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS document_templates (
            template_id INTEGER PRIMARY KEY AUTOINCREMENT,
            hospital_name TEXT NOT NULL,
            service_type TEXT NOT NULL,
            required_documents TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(hospital_name, service_type)
        )
    """)

    # System logs table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS system_logs (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            hospital_name TEXT,
            details TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Insert default admin
    admin_hash = bcrypt.hashpw("eddie2026".encode(), bcrypt.gensalt()).decode()
    cursor.execute("""
        INSERT OR IGNORE INTO hospitals (hospital_name, password_hash, county, status)
        VALUES (?, ?, ?, ?)
    """, ("ADMIN", admin_hash, "Nairobi", "active"))

    # Insert sample hospitals
    sample_hospitals = [
        ("Nairobi General Hospital", "nairobi123", "Nairobi"),
        ("Mombasa Coast Hospital", "mombasa123", "Mombasa"),
        ("Kisumu Western Hospital", "kisumu123", "Kisumu"),
        ("Nakuru Central Hospital", "nakuru123", "Nakuru"),
    ]
    for name, pwd, county in sample_hospitals:
        pwd_hash = bcrypt.hashpw(pwd.encode(), bcrypt.gensalt()).decode()
        cursor.execute("""
            INSERT OR IGNORE INTO hospitals (hospital_name, password_hash, county, status)
            VALUES (?, ?, ?, ?)
        """, (name, pwd_hash, county, "active"))

    # Insert default document templates
    default_templates = [
        ("SYSTEM", "outpatient", str(["Patient ID Copy", "Claim Form", "Receipt"])),
        ("SYSTEM", "inpatient", str(["Patient ID Copy", "Admission Form", "Discharge Summary", "Claim Form", "Receipt"])),
        ("SYSTEM", "maternity", str(["Patient ID Copy", "Antenatal Card", "Delivery Notes", "Claim Form", "Receipt"])),
        ("SYSTEM", "surgery", str(["Patient ID Copy", "Surgery Request", "Consent Form", "Claim Form", "Receipt"])),
        ("SYSTEM", "lab", str(["Patient ID Copy", "Lab Request", "Lab Results", "Claim Form", "Receipt"])),
        ("SYSTEM", "pharmacy", str(["Patient ID Copy", "Prescription", "Claim Form", "Receipt"])),
        ("SYSTEM", "imaging", str(["Patient ID Copy", "Imaging Request", "Radiologist Report", "Claim Form", "Receipt"])),
        ("SYSTEM", "dental", str(["Patient ID Copy", "Dental Notes", "Claim Form", "Receipt"])),
    ]
    for hosp, svc_type, docs in default_templates:
        cursor.execute("""
            INSERT OR IGNORE INTO document_templates (hospital_name, service_type, required_documents)
            VALUES (?, ?, ?)
        """, (hosp, svc_type, docs))

    conn.commit()
    conn.close()

    print("=" * 60)
    print("SHA CLAIM GUARD - DATABASE INITIALIZED")
    print("=" * 60)
    print(f"Database file: {DB_PATH}")
    print("Tables created: hospitals, sha_tariff, icd10_codes, claims, claim_documents, document_templates, system_logs")
    print("Default admin: ADMIN / eddie2026")
    print("Sample hospitals created: 4")
    print("Document templates created: 8")
    print("=" * 60)

if __name__ == "__main__":
    init_database()
