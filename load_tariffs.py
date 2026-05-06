"""
SHA Claim Guard - Data Loader
Populates tariff and ICD-10 tables with starter data.
"""
import sqlite3
from datetime import datetime

DB_PATH = "sha_claims.db"

def load_data():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 50 SHA Service Codes
    tariffs = [
        ("CONSULT-GEN", "General Consultation", "outpatient", 1000.0, 1000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("CONSULT-SPEC", "Specialist Consultation", "consultation", 2000.0, 2000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("CONSULT-EMER", "Emergency Consultation", "consultation", 1500.0, 1500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("CONSULT-REV", "Consultation Review", "consultation", 800.0, 800.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("CONSULT-TELE", "Telemedicine Consultation", "consultation", 600.0, 600.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-MALARIA", "Malaria Parasite Test (MPs)", "lab", 300.0, 300.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-CBC", "Complete Blood Count (CBC)", "lab", 450.0, 450.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-URINAL", "Urinalysis", "lab", 250.0, 250.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-HIV", "HIV Rapid Test", "lab", 200.0, 200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-TB", "TB GeneXpert Test", "lab", 1500.0, 1500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-SUGAR", "Blood Sugar (RBS/FBS)", "lab", 200.0, 200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-HB", "Haemoglobin (Hb)", "lab", 200.0, 200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-WIDAL", "Widal Test (Typhoid)", "lab", 350.0, 350.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-UREA", "Urea/Electrolytes", "lab", 600.0, 600.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("LAB-LIVER", "Liver Function Test", "lab", 800.0, 800.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-PARA", "Paracetamol Tablets", "pharmacy", 50.0, 50.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-AMOX", "Amoxicillin Capsules", "pharmacy", 150.0, 150.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-METRO", "Metronidazole Tablets", "pharmacy", 120.0, 120.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-IBU", "Ibuprofen Tablets", "pharmacy", 80.0, 80.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-ARTE", "Artemether-Lumefantrine (AL)", "pharmacy", 200.0, 200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-OMEP", "Omeprazole Capsules", "pharmacy", 100.0, 100.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-CETR", "Cetirizine Tablets", "pharmacy", 90.0, 90.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PHARM-SALB", "Salbutamol Inhaler", "pharmacy", 350.0, 350.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("MAT-DEL-NORM", "Normal Delivery", "maternity", 8000.0, 8000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("MAT-DEL-CS", "Caesarean Section (CS)", "maternity", 25000.0, 25000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("MAT-ANC", "Antenatal Care Visit", "maternity", 500.0, 500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("MAT-PP", "Postpartum Care", "maternity", 1000.0, 1000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PROC-DRESS", "Wound Dressing", "outpatient", 300.0, 300.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PROC-INJ", "Injection Administration", "outpatient", 150.0, 150.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PROC-NEB", "Nebulization", "outpatient", 400.0, 400.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PROC-STITCH", "Suture/Removal of Stitches", "outpatient", 500.0, 500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("PROC-CATH", "Urinary Catheterization", "outpatient", 600.0, 600.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("BED-GEN", "General Ward Bed (per day)", "inpatient", 1200.0, 1200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("BED-SEMI", "Semi-Private Ward Bed (per day)", "inpatient", 2000.0, 2000.0, 20.0, 0, "2024-01-01", "2026-12-31"),
        ("BED-PRIV", "Private Ward Bed (per day)", "inpatient", 3500.0, 3500.0, 50.0, 0, "2024-01-01", "2026-12-31"),
        ("BED-ICU", "ICU Bed (per day)", "inpatient", 8000.0, 8000.0, 50.0, 1, "2024-01-01", "2026-12-31"),
        ("BED-HDU", "HDU Bed (per day)", "inpatient", 5000.0, 5000.0, 30.0, 1, "2024-01-01", "2026-12-31"),
        ("IMG-XRAY-CHEST", "Chest X-Ray", "imaging", 800.0, 800.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("IMG-XRAY-LIMB", "Limb X-Ray", "imaging", 700.0, 700.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("IMG-US-ABDO", "Abdominal Ultrasound", "imaging", 1200.0, 1200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("IMG-US-PEL", "Pelvic Ultrasound", "imaging", 1200.0, 1200.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("IMG-US-OBS", "Obstetric Ultrasound", "imaging", 1500.0, 1500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("IMG-CT", "CT Scan", "imaging", 8000.0, 8000.0, 50.0, 1, "2024-01-01", "2026-12-31"),
        ("IMG-MRI", "MRI Scan", "imaging", 15000.0, 15000.0, 50.0, 1, "2024-01-01", "2026-12-31"),
        ("IMG-ECHO", "Echocardiogram", "imaging", 2500.0, 2500.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("DENT-EXTR", "Tooth Extraction", "dental", 500.0, 500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("DENT-FILL", "Dental Filling", "dental", 1500.0, 1500.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("DENT-CLEAN", "Dental Cleaning/Scaling", "dental", 1000.0, 1000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("SURG-APPEN", "Appendectomy", "surgery", 35000.0, 35000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("SURG-HERN", "Hernia Repair", "surgery", 25000.0, 25000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("SURG-LAP", "Laparotomy", "surgery", 40000.0, 40000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("SURG-D&C", "Dilation & Curettage (D&C)", "surgery", 12000.0, 12000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("SURG-ORIF", "ORIF Fracture", "surgery", 45000.0, 45000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("THEAT-MINOR", "Minor Theatre Procedure", "surgery", 5000.0, 5000.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("THEAT-MAJOR", "Major Theatre Procedure", "surgery", 15000.0, 15000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
        ("ANAEST-LOCAL", "Local Anaesthesia", "surgery", 800.0, 800.0, 0.0, 0, "2024-01-01", "2026-12-31"),
        ("ANAEST-GEN", "General Anaesthesia", "surgery", 5000.0, 5000.0, 0.0, 1, "2024-01-01", "2026-12-31"),
    ]

    cursor.executemany("""
        INSERT OR IGNORE INTO sha_tariff 
        (service_code, description, category, outpatient_limit, inpatient_limit, copay_percent, requires_preauth, valid_from_date, valid_until_date)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, tariffs)

    # 30 ICD-10 Codes
    icd10_codes = [
        ("B50.9", "Plasmodium falciparum malaria, uncomplicated", "infectious", "LAB-MALARIA,PHARM-ARTE"),
        ("J06.9", "Acute upper respiratory infection, unspecified", "respiratory", "CONSULT-GEN,PHARM-AMOX,PHARM-PARA"),
        ("A09", "Diarrhoea and gastroenteritis of presumed infectious origin", "digestive", "CONSULT-GEN,PHARM-METRO,PHARM-OMEP,PROC-INJ"),
        ("N39.0", "Urinary tract infection, site not specified", "urinary", "CONSULT-GEN,LAB-URINAL,PHARM-AMOX"),
        ("O80", "Single spontaneous delivery", "maternity", "MAT-DEL-NORM,MAT-ANC,MAT-PP"),
        ("I10", "Essential (primary) hypertension", "cardiovascular", "CONSULT-SPEC,LAB-CBC,LAB-UREA,PHARM-OMEP"),
        ("E11.9", "Type 2 diabetes mellitus without complications", "endocrine", "CONSULT-SPEC,LAB-SUGAR,LAB-CBC,PHARM-METRO"),
        ("J18.9", "Pneumonia, unspecified organism", "respiratory", "CONSULT-SPEC,LAB-CBC,IMG-XRAY-CHEST,PHARM-AMOX,PHARM-PARA"),
        ("A01.0", "Typhoid fever", "infectious", "CONSULT-GEN,LAB-WIDAL,PHARM-AMOX,PHARM-PARA"),
        ("K29.7", "Gastritis, unspecified", "digestive", "CONSULT-GEN,PHARM-OMEP,PHARM-AMOX"),
        ("R50.9", "Fever, unspecified", "general", "CONSULT-GEN,LAB-MALARIA,LAB-CBC,PHARM-PARA,PHARM-ARTE"),
        ("S72.0", "Fracture of femur", "injury", "SURG-ORIF,IMG-XRAY-LIMB,BED-GEN,ANAEST-GEN"),
        ("K35.8", "Acute appendicitis, other and unspecified", "digestive", "SURG-APPEN,BED-GEN,ANAEST-GEN,PHARM-AMOX"),
        ("O82", "Single delivery by caesarean section", "maternity", "MAT-DEL-CS,MAT-ANC,MAT-PP,BED-SEMI"),
        ("Z38.0", "Singleton, born in hospital", "maternity", "MAT-DEL-NORM,MAT-PP"),
        ("B74.9", "Filariasis, unspecified", "infectious", "CONSULT-GEN,PHARM-ALB"),
        ("J45.9", "Asthma, unspecified", "respiratory", "CONSULT-SPEC,PHARM-SALB,PHARM-PARA,PROC-NEB"),
        ("N20.0", "Calculus of kidney", "urinary", "CONSULT-SPEC,LAB-URINAL,IMG-US-ABDO,PHARM-PARA"),
        ("H66.9", "Otitis media, unspecified", "ENT", "CONSULT-GEN,PHARM-AMOX,PHARM-PARA"),
        ("K25.9", "Gastric ulcer, unspecified as acute or chronic", "digestive", "CONSULT-SPEC,PHARM-OMEP,PHARM-AMOX"),
        ("M54.5", "Low back pain", "musculoskeletal", "CONSULT-GEN,IMG-XRAY-LIMB,PHARM-PARA,PHARM-IBU"),
        ("O13", "Gestational hypertension without significant proteinuria", "maternity", "MAT-ANC,CONSULT-SPEC,LAB-UREA"),
        ("P07.3", "Other preterm infants", "maternity", "MAT-DEL-NORM,BED-ICU"),
        ("C50.9", "Malignant neoplasm of breast, unspecified", "oncology", "SURG-LAP,BED-PRIV,IMG-CT"),
        ("D64.9", "Anaemia, unspecified", "hematology", "CONSULT-GEN,LAB-CBC,PHARM-FE"),
        ("F32.9", "Depressive episode, unspecified", "mental", "CONSULT-SPEC"),
        ("G40.9", "Epilepsy, unspecified", "neurological", "CONSULT-SPEC,PHARM-PHEN"),
        ("H52.7", "Refractive anomaly, unspecified", "ophthalmology", "CONSULT-GEN"),
        ("L30.9", "Dermatitis, unspecified", "dermatology", "CONSULT-GEN,PHARM-CETR,PROC-DRESS"),
        ("Q53.1", "Undescended testicle, unilateral", "pediatric", "SURG-HERN,BED-GEN"),
    ]

    cursor.executemany("""
        INSERT OR IGNORE INTO icd10_codes (code, description, category, common_service_codes)
        VALUES (?, ?, ?, ?)
    """, icd10_codes)

    conn.commit()
    conn.close()

    print("=" * 60)
    print("SHA CLAIM GUARD - DATA LOADED")
    print("=" * 60)
    print(f"Tariff codes: {len(tariffs)}")
    print(f"ICD-10 codes: {len(icd10_codes)}")
    print("=" * 60)

if __name__ == "__main__":
    load_data()
