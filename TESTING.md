# Testing Checklist

## 10 Sample Claims

### 1. Valid Outpatient Claim (Expected: 90-100% Green)
- Patient ID: `12345678`
- Name: `John Kamau`
- Date: Today
- Facility: `NRB001`
- Doctor: `Dr. Wanjiku`
- KMPDB: `123456`
- Service: `CONSULT-GEN`
- Diagnosis: `J06.9 - Acute upper respiratory infection`
- Amount: `1000`
- Documents: Upload ID Copy + Prescription

### 2. Valid Lab Claim (Expected: 90-100% Green)
- Patient ID: `23456789`
- Service: `LAB-MALARIA`
- Diagnosis: `B50.9 - Plasmodium falciparum malaria`
- Amount: `300`
- Documents: Upload Test Request + Test Results + ID Copy

### 3. Valid Imaging Claim (Expected: 90-100% Green)
- Patient ID: `34567890`
- Service: `IMG-XRAY-CHEST`
- Diagnosis: `J18.9 - Pneumonia`
- Amount: `800`
- Documents: Upload Imaging Request + Radiologist Report + ID Copy

### 4. Under-billing Warning (Expected: 70-89% Yellow)
- Service: `CONSULT-GEN`
- Amount: `100` (limit is 1000)
- Documents: All uploaded

### 5. Missing Document (Expected: 70-89% Yellow)
- Service: `IMG-XRAY-CHEST`
- Amount: `800`
- Documents: Only upload ID Copy, skip Radiologist Report

### 6. Invalid Patient ID (Expected: 0-69% Red)
- Patient ID: `12345` (only 5 digits)
- Service: `CONSULT-GEN`
- Amount: `1000`

### 7. Future Date (Expected: 0-69% Red)
- Service Date: Tomorrow
- Service: `CONSULT-GEN`
- Amount: `1000`

### 8. Missing Everything (Expected: 0-69% Red)
- Leave most fields empty
- Amount: `0`

### 9. Invalid KMPDB (Expected: 0-69% Red)
- KMPDB: `12345` (5 digits instead of 6)
- Service: `CONSULT-GEN`
- Amount: `1000`

### 10. Maternity Mismatch (Expected: 0-69% Red)
- Service: `MAT-DEL-NORM` (maternity)
- Diagnosis: `J06.9` (respiratory, not O-code)
- Amount: `8000`
- Documents: All maternity docs uploaded

## Document Upload Tests

1. Upload PDF for Imaging Request → Should accept
2. Upload JPG for Radiologist Report → Should accept
3. Upload PNG for Prescription → Should accept
4. Skip a required document → Should deduct 10 points and show error
5. Upload file >10MB → Should show warning
