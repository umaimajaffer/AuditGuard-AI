import os, re, csv, io, json
from datetime import datetime
from collections import defaultdict
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, session
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from flask_sqlalchemy import SQLAlchemy
import pandas as pd
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-demo-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "auditguard.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
db = SQLAlchemy(app)

ALLOWED_DOCS = {"pdf", "png", "jpg", "jpeg", "webp"}
ALLOWED_SHEETS = {"csv", "xlsx", "xls"}

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    transaction_ref = db.Column(db.String(100), nullable=False)
    supplier = db.Column(db.String(200), nullable=False)
    invoice_number = db.Column(db.String(100), nullable=False)
    invoice_date = db.Column(db.String(40), default="")
    invoice_amount = db.Column(db.Float, default=0)
    payment_amount = db.Column(db.Float, default=0)
    payment_date = db.Column(db.String(40), default="")
    payment_reference = db.Column(db.String(100), default="")
    required_docs = db.Column(db.String(300), default="invoice,receipt,approval")
    uploaded_docs = db.Column(db.String(500), default="")
    status = db.Column(db.String(40), default="Pending")
    reviewer_note = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Alert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey("transaction.id"), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    severity = db.Column(db.String(30), default="Medium")
    reason = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    transaction = db.relationship("Transaction", backref="alerts")

def allowed_file(name, extensions):
    return "." in name and name.rsplit(".", 1)[1].lower() in extensions

def money(value):
    try: return float(str(value).replace(",", "").replace("Rs.", "").replace("PKR", "").strip() or 0)
    except (ValueError, TypeError): return 0.0

def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

def seed_demo():
    if User.query.count() == 0:
        db.session.add(User(username="admin", password_hash=generate_password_hash("admin123")))
    if Transaction.query.count() == 0:
        demo = [
            ("TXN-1001","Alpha Traders","INV-501","2026-11-01",45000,45000,"2026-11-03","PAY-001","invoice,receipt,approval","invoice,receipt,approval"),
            ("TXN-1002","Bright Supplies","INV-502","2026-11-02",72000,72000,"2026-11-04","PAY-002","invoice,receipt,approval","invoice,approval"),
            ("TXN-1003","Alpha Traders","INV-501","2026-11-01",45000,45000,"2026-11-05","PAY-003","invoice,receipt,approval","invoice,receipt,approval"),
            ("TXN-1004","City Office","INV-504","2026-11-05",18000,25000,"2026-11-06","PAY-004","invoice,receipt,approval","invoice,receipt"),
            ("TXN-1005","Delta Services","INV-505","2026-11-08",250000,250000,"2026-11-09","PAY-005","invoice,receipt,approval","invoice,receipt,approval"),
        ]
        for row in demo:
            db.session.add(Transaction(transaction_ref=row[0], supplier=row[1], invoice_number=row[2],
                invoice_date=row[3], invoice_amount=row[4], payment_amount=row[5], payment_date=row[6],
                payment_reference=row[7], required_docs=row[8], uploaded_docs=row[9]))
    db.session.commit()
    run_analysis()

def run_analysis():
    Alert.query.delete()
    db.session.flush()
    txns = Transaction.query.order_by(Transaction.id).all()
    seen = defaultdict(list)
    for t in txns:
        key = (normalize(t.supplier), normalize(t.invoice_number), round(t.invoice_amount, 2))
        seen[key].append(t)
    for group in seen.values():
        if len(group) > 1:
            for t in group:
                db.session.add(Alert(transaction_id=t.id, category="Possible Duplicate", severity="High",
                    reason=f"Supplier, invoice number and amount match {len(group)-1} other transaction(s). Review the related records."))

    for t in txns:
        if t.payment_amount and t.invoice_amount and abs(t.payment_amount - t.invoice_amount) > 0.01:
            db.session.add(Alert(transaction_id=t.id, category="Amount Mismatch", severity="High",
                reason=f"Invoice amount is {t.invoice_amount:,.2f}, while payment amount is {t.payment_amount:,.2f}. Confirm partial payment, tax or credit-note explanations."))
        required = {x.strip().lower() for x in (t.required_docs or "").split(",") if x.strip()}
        uploaded = {x.strip().lower() for x in (t.uploaded_docs or "").split(",") if x.strip()}
        missing = sorted(required - uploaded)
        if missing:
            db.session.add(Alert(transaction_id=t.id, category="Missing Evidence", severity="Medium",
                reason="Required document(s) not recorded as available: " + ", ".join(missing) + "."))
        if t.payment_amount > 100000:
            db.session.add(Alert(transaction_id=t.id, category="Unusual Amount", severity="Medium",
                reason=f"Payment amount {t.payment_amount:,.2f} exceeds the demo review threshold of 100,000. This is a review indicator, not proof of fraud."))
    db.session.commit()

def extract_invoice_text(path):
    ext = path.rsplit(".", 1)[-1].lower()
    try:
        if ext == "pdf":
            import pytesseract
            from pdf2image import convert_from_path
            pages = convert_from_path(path, first_page=1, last_page=2)
            return "\n".join(pytesseract.image_to_string(p) for p in pages)
        if ext in {"png", "jpg", "jpeg", "webp"}:
            import pytesseract
            from PIL import Image
            return pytesseract.image_to_string(Image.open(path))
    except Exception:
        return ""
    return ""

@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("dashboard"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
        if user and check_password_hash(user.password_hash, request.form.get("password", "")):
            session["user_id"] = user.id
            session["username"] = user.username
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
def dashboard():
    total = Transaction.query.count()
    alerts = Alert.query.count()
    missing = Alert.query.filter_by(category="Missing Evidence").count()
    high = Alert.query.filter_by(severity="High").count()
    recent = Transaction.query.order_by(Transaction.created_at.desc()).limit(6).all()
    return render_template("dashboard.html", total=total, alerts=alerts, missing=missing, high=high, recent=recent)

@app.route("/transactions")
def transactions():
    q = request.args.get("q", "").strip()
    query = Transaction.query
    if q:
        query = query.filter(db.or_(Transaction.transaction_ref.ilike(f"%{q}%"),
            Transaction.supplier.ilike(f"%{q}%"), Transaction.invoice_number.ilike(f"%{q}%")))
    rows = query.order_by(Transaction.id.desc()).all()
    return render_template("transactions.html", rows=rows, q=q)

@app.route("/transaction/<int:txn_id>", methods=["GET", "POST"])
def transaction_detail(txn_id):
    t = Transaction.query.get_or_404(txn_id)
    if request.method == "POST":
        t.status = request.form.get("status", "Pending")
        t.reviewer_note = request.form.get("reviewer_note", "").strip()
        db.session.commit()
        flash("Review information saved.", "success")
        return redirect(url_for("transaction_detail", txn_id=t.id))
    return render_template("transaction_detail.html", t=t)

@app.route("/import", methods=["GET", "POST"])
def import_file():
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Please choose a CSV or Excel file.", "warning")
            return redirect(url_for("import_file"))
        if not allowed_file(f.filename, ALLOWED_SHEETS):
            flash("Unsupported file. Upload CSV, XLSX or XLS.", "danger")
            return redirect(url_for("import_file"))
        try:
            data = pd.read_csv(f) if f.filename.lower().endswith(".csv") else pd.read_excel(f)
            data.columns = [str(c).strip().lower().replace(" ", "_") for c in data.columns]
            aliases = {
                "transaction_ref": ["transaction_ref", "transaction_id", "reference", "txn_ref"],
                "supplier": ["supplier", "supplier_name", "vendor"],
                "invoice_number": ["invoice_number", "invoice_no", "invoice"],
                "invoice_date": ["invoice_date", "date"],
                "invoice_amount": ["invoice_amount", "invoice_total", "amount"],
                "payment_amount": ["payment_amount", "paid_amount", "payment"],
                "payment_date": ["payment_date"],
                "payment_reference": ["payment_reference", "payment_ref"],
                "required_docs": ["required_docs", "required_documents"]
            }
            def getval(row, field, default=""):
                for col in aliases[field]:
                    if col in row.index and pd.notna(row[col]): return row[col]
                return default
            count = 0
            for _, row in data.iterrows():
                supplier = str(getval(row, "supplier")).strip()
                invoice = str(getval(row, "invoice_number")).strip()
                if not supplier or not invoice: continue
                db.session.add(Transaction(
                    transaction_ref=str(getval(row, "transaction_ref", f"IMP-{datetime.now():%H%M%S}-{count+1}")),
                    supplier=supplier, invoice_number=invoice, invoice_date=str(getval(row, "invoice_date", "")),
                    invoice_amount=money(getval(row, "invoice_amount", 0)), payment_amount=money(getval(row, "payment_amount", 0)),
                    payment_date=str(getval(row, "payment_date", "")), payment_reference=str(getval(row, "payment_reference", "")),
                    required_docs=str(getval(row, "required_docs", "invoice,receipt,approval")), uploaded_docs=""
                ))
                count += 1
            db.session.commit()
            run_analysis()
            flash(f"Imported {count} transaction(s) and refreshed review checks.", "success")
            return redirect(url_for("transactions"))
        except Exception as e:
            db.session.rollback()
            flash(f"Could not read the file: {e}", "danger")
    return render_template("import.html")

@app.route("/documents", methods=["GET", "POST"])
def documents():
    if request.method == "POST":
        t = Transaction.query.get_or_404(request.form.get("transaction_id", type=int))
        doc_type = request.form.get("doc_type", "invoice").lower()
        f = request.files.get("document")
        if not f or not f.filename:
            flash("Choose a document to upload.", "warning")
            return redirect(url_for("documents"))
        if not allowed_file(f.filename, ALLOWED_DOCS):
            flash("Allowed document types: PDF, PNG, JPG and WEBP.", "danger")
            return redirect(url_for("documents"))
        safe = secure_filename(f.filename)
        stored = f"{t.id}_{datetime.now():%Y%m%d%H%M%S}_{safe}"
        path = os.path.join(app.config["UPLOAD_FOLDER"], stored)
        f.save(path)
        current = {x for x in (t.uploaded_docs or "").split(",") if x}
        current.add(doc_type)
        t.uploaded_docs = ",".join(sorted(current))
        text = extract_invoice_text(path) if doc_type == "invoice" else ""
        db.session.commit()
        run_analysis()
        flash("Document uploaded and evidence status updated." + (" OCR text was extracted; verify it manually." if text else ""), "success")
        if text:
            session["ocr_preview"] = text[:2500]
        return redirect(url_for("documents"))
    return render_template("documents.html", rows=Transaction.query.order_by(Transaction.id.desc()).all(),
                           ocr_preview=session.pop("ocr_preview", None))

@app.route("/alerts")
def alerts():
    rows = Alert.query.order_by(Alert.created_at.desc()).all()
    return render_template("alerts.html", rows=rows)

@app.route("/run-analysis", methods=["POST"])
def analyze():
    run_analysis()
    flash("All transaction checks have been refreshed.", "success")
    return redirect(request.referrer or url_for("alerts"))

@app.route("/reports")
def reports():
    rows = Alert.query.order_by(Alert.category, Alert.transaction_id).all()
    return render_template("reports.html", rows=rows)

@app.route("/reports/csv")
def export_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Transaction Ref","Supplier","Invoice Number","Invoice Amount","Payment Amount","Alert Category","Severity","Reason","Review Status"])
    for a in Alert.query.order_by(Alert.id).all():
        t = a.transaction
        writer.writerow([t.transaction_ref,t.supplier,t.invoice_number,t.invoice_amount,t.payment_amount,a.category,a.severity,a.reason,t.status])
    mem = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    mem.seek(0)
    return send_file(mem, mimetype="text/csv", as_attachment=True, download_name="auditguard_exception_report.csv")

@app.route("/reports/pdf")
def export_pdf():
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    story = [Paragraph("AuditGuard AI – Audit Support Report", styles["Title"]),
             Paragraph(f"Generated: {datetime.now():%d %B %Y, %I:%M %p}", styles["Normal"]), Spacer(1, 14)]
    data = [["Ref","Supplier","Invoice","Category","Severity","Reason","Status"]]
    for a in Alert.query.order_by(Alert.id).all():
        t = a.transaction
        data.append([t.transaction_ref, t.supplier, t.invoice_number, a.category, a.severity, Paragraph(a.reason, styles["BodyText"]), t.status])
    if len(data) == 1: data.append(["—","No exceptions","","","","No alerts currently recorded.","—"])
    table = Table(data, repeatRows=1, colWidths=[65,95,70,95,55,330,65])
    table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#17324D")),("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("GRID",(0,0),(-1,-1),0.4,colors.HexColor("#D6DEE7")),("VALIGN",(0,0),(-1,-1),"TOP"),
        ("FONTSIZE",(0,0),(-1,-1),8),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F2F6FA")]),
        ("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5),
    ]))
    story.append(table)
    doc.build(story)
    buffer.seek(0)
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name="auditguard_exception_report.pdf")

@app.route("/settings")
def settings():
    return render_template("settings.html")

@app.cli.command("reset-demo")
def reset_demo():
    db.drop_all()
    db.create_all()
    seed_demo()
    print("Demo database reset. Login: admin / admin123")

with app.app_context():
    db.create_all()
    seed_demo()

if __name__ == "__main__":
    app.run(debug=True)
