# AuditGuard AI

A local Flask + SQLite prototype for financial transaction review and audit support.

## Features
- Demo login and dashboard
- CSV / Excel transaction import
- Supporting-document upload and evidence checklist
- Exact duplicate candidate detection
- Configurable demo anomaly threshold
- Invoice-to-payment amount comparison
- Explainable alerts and reviewer notes/status
- CSV and PDF exception reports
- Optional OCR for invoice images/PDFs

> This is a student prototype. Alerts are review indicators, not proof of fraud. Use synthetic or anonymized data only. It does not connect to live banks or approve, block, or reverse payments.

## 1. Requirements
- Python 3.10 or newer
- Internet only if you need to install Python packages
- Optional OCR: Tesseract OCR installed on your computer. For PDF OCR, Poppler is also required.

## 2. Setup (Windows)
Open PowerShell in this project folder:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

If PowerShell blocks activation, run:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

Then open: http://127.0.0.1:5000

## 3. Demo login
- Username: `admin`
- Password: `admin123`

Change the demo credentials and `SECRET_KEY` before any deployment. This demo login is not production-grade authentication.

## 4. Import format
Use the included `sample_transactions.csv`. Required columns:
- `supplier`
- `invoice_number`

Recommended columns:
- `transaction_ref`
- `invoice_date`
- `invoice_amount`
- `payment_amount`
- `payment_date`
- `payment_reference`
- `required_docs`

`required_docs` is a comma-separated list, e.g. `invoice,receipt,approval`.

## 5. OCR notes
OCR is optional. The application will still work without Tesseract/Poppler. If OCR is unavailable, uploaded documents are still recorded as evidence, but text extraction will not run. Always verify extracted invoice values manually.

## 6. Database
SQLite database `auditguard.db` is created automatically on first run. To reset the demo data:
```powershell
flask --app app reset-demo
```
This deletes local demo records and recreates sample records.

## 7. Important limitations
- Duplicate detection is rule-based and may produce false positives.
- The high-amount threshold is a demonstration rule (100,000) and should be configurable for a real organization.
- OCR extraction is optional and not automatically reconciled into transaction fields in this version.
- Uploaded documents are stored locally in `uploads/`.
- No live banking integration, payment execution, or autonomous fraud determination.
- Before real deployment, add strong authentication, role-based access, CSRF protection, encryption, secure file scanning, audit logging, backups, retention controls, and security testing.
