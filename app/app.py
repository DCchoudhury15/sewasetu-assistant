# -*- coding: utf-8 -*-
"""
Sewa Setu - Old Age Pension Portal
Government of Purvanchal, Department of Social Welfare

Developed by: Netlink Infosolutions Pvt Ltd (2023)
Maintained in-house since 02/2026.
"""

import os
import io
import re
import random
import secrets
import uuid
import hashlib
import json
import configparser
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    """The portal's clock is Indian Standard Time regardless of where the server runs."""
    return datetime.now(IST).replace(tzinfo=None)

import requests
import psycopg2
from flask import (Flask, request, session, redirect, url_for, render_template,
                   flash, send_file, abort)
from fpdf import FPDF
from werkzeug.security import check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

config = configparser.ConfigParser()
config.read(os.path.join(BASE_DIR, "config", "app.ini"))

app = Flask(__name__)
# The session cookie carries who is signed in (including admin), so its signing key
# must be secret and per deployment. It used to sit in config/app.ini, which made
# every session forgeable by anyone who had seen the code.
_secret = os.environ.get("SECRET_KEY", "")
if len(_secret) < 32:
    raise RuntimeError("set SECRET_KEY to a random value of at least 32 characters")
app.secret_key = _secret
# Two hours: elderly applicants fill the form slowly; the draft lives in the session.
app.config["PERMANENT_SESSION_LIFETIME"] = 7200
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"   # no cross-site form posts to admin actions
app.config["SESSION_COOKIE_SECURE"] = os.environ.get(
    "PUBLIC_BASE_URL", "").startswith("https://")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
if ADMIN_PASSWORD in ("change-me-before-deploying",):
    ADMIN_PASSWORD = ""   # the compose placeholder never works as a password

# An applicant may hold at most one application in these states at a time.
# WITHDRAWN and REJECTED applications do not block a fresh application.
ACTIVE_STATUSES = ("PENDING", "APPROVED", "DEEMED_APPROVED")

SMS_GATEWAY_URL = config.get("app", "sms_gateway_url")
OTP_VALIDITY_SECONDS = config.getint("app", "otp_validity_seconds")
UPLOAD_DIR = config.get("app", "upload_dir")
# The department can move the window by notification without a code change:
# SCHEME_DEADLINE in the environment wins over config/app.ini. Time is IST.
SCHEME_DEADLINE = datetime.strptime(
    os.environ.get("SCHEME_DEADLINE") or config.get("pension", "scheme_deadline"),
    "%Y-%m-%d %H:%M")
MIN_AGE = config.getint("pension", "min_age")
SLA_DAYS = config.getint("pension", "sla_days")

BLOCKS = ["Sonari", "Rajapara", "Dhemaji Pathar", "Borgaon", "Namti", "Khelua"]

import logging
_logdir = "/var/log/sewasetu"
try:
    os.makedirs(_logdir, exist_ok=True)
    _fh = logging.FileHandler(os.path.join(_logdir, "sewasetu-app.log"))
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s in app: %(message)s"))
    app.logger.addHandler(_fh)
    app.logger.setLevel(logging.INFO)
except Exception:
    pass


def get_db():
    return psycopg2.connect(
        host=config.get("database", "host"),
        port=config.get("database", "port"),
        dbname=config.get("database", "name"),
        user=config.get("database", "user"),
        password=config.get("database", "password"),
    )


def sanitize(value, maxlen=100):
    # Trim whitespace and cap at the column width, counting characters (not
    # bytes) so Assamese/Bangla names are stored intact.
    if value is None:
        return ""
    return value.strip()[:maxlen]


def hash_password(p):
    return hashlib.sha256(p.encode("utf-8")).hexdigest()


def send_sms(mobile, text):
    try:
        requests.post(SMS_GATEWAY_URL + "/api/send",
                      json={"to": mobile, "text": text}, timeout=5)
    except Exception as e:
        app.logger.error("sms gateway error: %s" % e)


# One-time passwords: the same rules for the web form and for signing in an assistant.
OTP_MAX_TRIES = 5            # wrong guesses before the code stops working
OTP_SENDS_PER_WINDOW = 5     # codes per mobile per window
OTP_SEND_WINDOW_SECONDS = 15 * 60


def valid_mobile(mobile):
    """A 10-digit Indian mobile number (starts with 6, 7, 8 or 9)."""
    return bool(re.fullmatch(r"[6-9]\d{9}", mobile or ""))


def issue_otp(mobile):
    """Create and send a new OTP. Returns an error message, or None when sent."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM otps WHERE mobile = %s AND created_at > %s",
                (mobile, now_ist() - timedelta(seconds=OTP_SEND_WINDOW_SECONDS)))
    if cur.fetchone()[0] >= OTP_SENDS_PER_WINDOW:
        cur.close(); conn.close()
        return ("Too many OTPs were sent to this number. Please wait 15 minutes "
                "and try again.")
    code = "%06d" % secrets.randbelow(1000000)
    cur.execute("INSERT INTO otps (mobile, code, created_at) VALUES (%s, %s, %s)",
                (mobile, code, now_ist()))
    conn.commit()
    cur.close(); conn.close()
    send_sms(mobile, "Your Sewa Setu OTP is %s. Valid for 5 minutes. Do not share it "
                     "with anyone." % code)
    return None


def check_otp(mobile, code):
    """Check the latest OTP for a mobile. Returns (ok, message).

    A code works once, for OTP_VALIDITY_SECONDS, and stops working after
    OTP_MAX_TRIES wrong guesses, so it cannot be guessed by trying many codes.
    """
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, code, created_at, attempts, used_at FROM otps "
                "WHERE mobile = %s ORDER BY id DESC LIMIT 1 FOR UPDATE", (mobile,))
    row = cur.fetchone()
    try:
        if not row or row[4] is not None:
            return False, "Please request a new OTP."
        otp_id, real, created, attempts, _ = row
        if attempts >= OTP_MAX_TRIES:
            return False, "Too many wrong tries. Please request a new OTP."
        if (now_ist() - created).total_seconds() > OTP_VALIDITY_SECONDS:
            app.logger.warning("otp expired mobile=%s" % mobile)
            return False, "OTP expired. Please request a new OTP."
        if not secrets.compare_digest(real, (code or "").strip()):
            cur.execute("UPDATE otps SET attempts = attempts + 1 WHERE id = %s", (otp_id,))
            left = OTP_MAX_TRIES - attempts - 1
            return False, ("Invalid OTP. %d tries left." % left if left
                           else "Too many wrong tries. Please request a new OTP.")
        cur.execute("UPDATE otps SET used_at = %s WHERE id = %s", (now_ist(), otp_id))
        return True, ""
    finally:
        conn.commit()
        cur.close(); conn.close()


def deadline_remaining():
    delta = SCHEME_DEADLINE - now_ist()
    if delta.total_seconds() <= 0:
        return None
    return int(delta.total_seconds() // 3600)


def new_application_no():
    return "SSP" + now_ist().strftime("%y") + str(random.randint(100000, 999999))


def write_audit(cur, app_id, action, actor, note=""):
    cur.execute("INSERT INTO audit_log (application_id, action, actor, note, at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (app_id, action, actor, note, now_ist()))


# ---------------------------------------------------------------------------
# Scheme rules: the single source of truth for what an application must satisfy.
# Every channel that creates an application (the web form, any API, any batch
# import) MUST go through validate_application() and create_application() so
# that no channel admits an application another channel would refuse.
# ---------------------------------------------------------------------------

def parse_dob(raw):
    try:
        return datetime.strptime((raw or "").strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def age_on(dob, on):
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


GENDERS = ("Male", "Female", "Other")
MARITAL_STATUSES = ("Married", "Unmarried", "Widowed")
MAX_AGE = 120
# Banks merged in 2019-20; their old IFSC codes stopped working in 2021, so a
# pension sent to one of them by DBT bounces. The bank gives a new code.
DEFUNCT_IFSC_PREFIXES = {
    "UTBI": "United Bank of India (now Punjab National Bank)",
    "ORBC": "Oriental Bank of Commerce (now Punjab National Bank)",
    "SYNB": "Syndicate Bank (now Canara Bank)",
    "ALLA": "Allahabad Bank (now Indian Bank)",
    "ANDB": "Andhra Bank (now Union Bank of India)",
    "CORP": "Corporation Bank (now Union Bank of India)",
    "VIJB": "Vijaya Bank (now Bank of Baroda)",
    "BKDN": "Dena Bank (now Bank of Baroda)",
}


def validate_application(data, doc_path):
    """Validate a complete application. Returns (errors, cleaned).

    `errors` is a list of plain-language problems (empty when valid);
    `cleaned` holds the normalised values ready for create_application().
    """
    errors = []
    cleaned = {
        "applicant_name": sanitize(data.get("applicant_name")),
        "village": (data.get("village") or "").strip(),
        "block": (data.get("block") or "").strip(),
        "gender": (data.get("gender") or "").strip(),
        "marital_status": (data.get("marital_status") or "").strip(),
        "husband_name": (data.get("husband_name") or "").strip(),
        "husband_employer": "",  # no longer collected (not a scheme requirement)
        "bank_account": re.sub(r"[\s-]", "", data.get("bank_account") or ""),
        "ifsc": re.sub(r"[\s-]", "", (data.get("ifsc") or "")).upper(),
        "doc_path": doc_path or "",
        "dob": None,
    }
    for label, key in (("full name", "applicant_name"), ("village", "village"),
                       ("block", "block"), ("bank account", "bank_account"),
                       ("IFSC code", "ifsc")):
        if not cleaned[key]:
            errors.append("%s is required" % label)
    # Column widths: a longer value used to fail with a database error, or (for the
    # name) be cut silently.
    for label, key in (("full name", "applicant_name"), ("village", "village"),
                       ("late husband's name", "husband_name")):
        if len((data.get(key) or "").strip()) > 100:
            errors.append("%s must be 100 characters or fewer" % label)
    if cleaned["gender"] not in GENDERS:
        errors.append("gender must be one of: " + ", ".join(GENDERS))
    if cleaned["marital_status"] not in MARITAL_STATUSES:
        errors.append("marital status must be one of: " + ", ".join(MARITAL_STATUSES))
    if cleaned["block"] and cleaned["block"] not in BLOCKS:
        errors.append("block must be one of: " + ", ".join(BLOCKS))
    if cleaned["bank_account"] and not re.fullmatch(r"\d{9,18}", cleaned["bank_account"]):
        errors.append("bank account number must be 9 to 18 digits")
    if cleaned["ifsc"] and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", cleaned["ifsc"]):
        errors.append("IFSC must be 11 characters, e.g. SBIN0003077")
    elif cleaned["ifsc"][:4] in DEFUNCT_IFSC_PREFIXES:
        errors.append("IFSC %s is an old %s code that no longer works for pension "
                      "payments; please get the new IFSC from the bank passbook or branch"
                      % (cleaned["ifsc"], DEFUNCT_IFSC_PREFIXES[cleaned["ifsc"][:4]]))
    dob = parse_dob(data.get("dob"))
    today = now_ist().date()
    if dob is None:
        errors.append("date of birth must be given as DD/MM/YYYY")
    elif dob > today:
        errors.append("date of birth cannot be in the future")
    elif age_on(dob, today) > MAX_AGE:
        errors.append("please check the date of birth (age over %d)" % MAX_AGE)
    else:
        cleaned["dob"] = dob
        if age_on(dob, today) < MIN_AGE:
            errors.append("applicant must be %d years of age or above" % MIN_AGE)
    if not cleaned["doc_path"]:
        errors.append("age proof document is required")
    if now_ist() > SCHEME_DEADLINE:
        errors.append("the application window has closed")
    return errors, cleaned


def active_application(cur, mobile):
    """The applicant's current live application, if any."""
    cur.execute("SELECT id, application_no, status FROM applications "
                "WHERE mobile = %s AND status IN %s "
                "ORDER BY submitted_at DESC LIMIT 1", (mobile, ACTIVE_STATUSES))
    return cur.fetchone()


class ActiveApplicationExists(Exception):
    """The mobile already holds a live application; carries (id, application_no, status)."""

    def __init__(self, existing, why="for this mobile number"):
        super().__init__("application %s (%s) already exists %s" % (existing[1], existing[2], why))
        self.existing = existing


class SamePersonExists(ActiveApplicationExists):
    """The same person (name and date of birth) already has a live application,
    from another mobile number. One person, one pension."""

    def __init__(self, existing):
        super().__init__(existing, "for a person with this name and date of birth")


def active_application_for_person(cur, name, dob):
    """A live application for the same name (any case) and date of birth, any mobile."""
    cur.execute("SELECT id, application_no, status FROM applications "
                "WHERE lower(applicant_name) = lower(%s) AND dob = %s AND status IN %s "
                "ORDER BY submitted_at DESC LIMIT 1", (name, dob, ACTIVE_STATUSES))
    return cur.fetchone()


def create_application(cur, mobile, cleaned, channel="portal", note=""):
    """Insert a validated application; ensure the status-portal account exists.

    Checks and inserts under a per-mobile lock, so two submissions for the same
    mobile cannot both pass the one-live-application rule. Raises
    ActiveApplicationExists if the mobile already has one. The caller commits.
    Returns (id, application_no).
    """
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (mobile,))
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                ("person:%s:%s" % (cleaned["applicant_name"].lower(), cleaned["dob"]),))
    existing = active_application(cur, mobile)
    if existing:
        raise ActiveApplicationExists(existing)
    same_person = active_application_for_person(cur, cleaned["applicant_name"], cleaned["dob"])
    if same_person:
        raise SamePersonExists(same_person)

    for _ in range(20):
        app_no = new_application_no()
        cur.execute("SELECT 1 FROM applications WHERE application_no = %s", (app_no,))
        if not cur.fetchone():
            break
    else:
        raise RuntimeError("could not find a free application number")
    cur.execute(
        """INSERT INTO applications
           (application_no, applicant_name, mobile, dob, gender, marital_status,
            husband_name, husband_employer, village, block, bank_account, ifsc,
            doc_path, status, submitted_at, channel)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDING',%s,%s)
           RETURNING id""",
        (app_no, cleaned["applicant_name"], mobile, cleaned["dob"], cleaned["gender"],
         cleaned["marital_status"], cleaned["husband_name"], cleaned["husband_employer"],
         cleaned["village"], cleaned["block"], cleaned["bank_account"], cleaned["ifsc"],
         cleaned["doc_path"], now_ist(), channel))
    new_id = cur.fetchone()[0]

    # status portal account; password is DOB as DDMMYYYY per dept. circular
    portal_pass = cleaned["dob"].strftime("%d%m%Y")
    cur.execute("SELECT count(*) FROM portal_users WHERE mobile = %s", (mobile,))
    if cur.fetchone()[0] == 0:
        cur.execute("INSERT INTO portal_users (mobile, password_hash) VALUES (%s,%s)",
                    (mobile, hash_password(portal_pass)))
    write_audit(cur, new_id, "SUBMIT", "applicant:%s" % mobile, note)
    return new_id, app_no


# Age proof: what a document must be, checked the same way for every channel.
MAX_DOC_BYTES = 5 * 1024 * 1024
DOC_SIGNATURES = {               # extension -> how the file must start
    "pdf": (b"%PDF",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}


def store_age_proof(mobile, filename, content):
    """Check and save an age-proof document. Returns (error, path); one is None.

    The stored name is made by the portal, never taken from the upload, so a
    name like '../../app/app.py' cannot write outside the upload folder and a
    second upload never overwrites someone else's file.
    """
    ext = (filename or "").lower().rsplit(".", 1)[-1]
    if ext not in DOC_SIGNATURES:
        return "Please upload a JPG, PNG or PDF file.", None
    if not content:
        return "The file is empty. Please upload the document again.", None
    if len(content) > MAX_DOC_BYTES:
        return "File is larger than 5 MB. Please upload a smaller file.", None
    if not content.startswith(DOC_SIGNATURES[ext]):
        return "This file is not a real %s. Please upload a photo or PDF of the document." \
            % ext.upper(), None
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    path = os.path.join(UPLOAD_DIR, "%s_%s.%s" % (mobile, uuid.uuid4().hex, ext))
    with open(path, "wb") as out:
        out.write(content)
    return None, path


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", hours_left=deadline_remaining(),
                           deadline=SCHEME_DEADLINE.strftime("%d %B %Y, %I:%M %p"))


@app.route("/assistant")
def assistant_help():
    pilot = os.environ.get("AGENT_PILOT_BLOCKS", "Sonari,Rajapara,Namti").split(",")
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    return render_template("assistant.html", pilot=pilot, base=base)


@app.route("/about")
def about():
    return render_template("about.html")


EVAL_DIR = os.path.join(BASE_DIR, "eval_results")


def load_eval_runs():
    """Eval runs saved by evals/run_evals.py, newest first."""
    runs = []
    if not os.path.isdir(EVAL_DIR):
        return runs
    for name in sorted(os.listdir(EVAL_DIR), reverse=True):
        if not (name.startswith("run-") and name.endswith(".json")):
            continue
        with open(os.path.join(EVAL_DIR, name), encoding="utf-8") as fh:
            runs.append(json.load(fh))
    return runs


@app.route("/eval-dashboard")
def eval_dashboard():
    runs = load_eval_runs()
    # By default show the newest run that played every persona; a run of a few
    # personas (checking one fix) is still listed and can be opened.
    most = 0
    for run in runs:
        most = max(most, len(run["personas"]))
    chosen = None
    wanted = request.args.get("run")
    for run in runs:
        if wanted is not None and run["run_id"] == wanted:
            chosen = run
            break
        if wanted is None and len(run["personas"]) == most:
            chosen = run
            break
    changes = []
    changes_file = os.path.join(EVAL_DIR, "changes.json")
    if os.path.exists(changes_file):
        with open(changes_file, encoding="utf-8") as fh:
            changes = json.load(fh)
    return render_template("eval_dashboard.html", runs=runs, run=chosen, changes=changes)


@app.route("/__gateway/", defaults={"subpath": ""})
@app.route("/__gateway/<path:subpath>")
def gateway_proxy(subpath):
    # Convenience proxy to the internal SMS gateway, so the OTP inbox is reachable
    # on the main site without opening a second port on the host. The gateway
    # itself runs only on the internal network.
    try:
        r = requests.get(SMS_GATEWAY_URL + "/" + subpath,
                         params=request.args, timeout=5)
        return (r.content, r.status_code,
                {"Content-Type": r.headers.get("Content-Type", "text/html")})
    except Exception as e:
        return ("SMS gateway unreachable: %s" % e, 502)


# ---------------------------------------------------------------------------
# Application flow: mobile -> OTP -> form steps -> upload -> declaration
# ---------------------------------------------------------------------------

@app.route("/apply", methods=["GET", "POST"])
def apply():
    if deadline_remaining() is None:
        flash("The application window for this scheme has closed.")
        return redirect(url_for("index"))
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        captcha = request.form.get("captcha", "")
        try:
            captcha_ok = int(captcha) == session.get("captcha_answer")
        except (ValueError, TypeError):
            captcha_ok = False
        if not captcha_ok:
            flash("Security check answer is incorrect. Please try again.")
            return render_template("apply.html", captcha_q=make_captcha())
        if not valid_mobile(mobile):
            flash("Please enter a valid 10-digit mobile number.")
            return render_template("apply.html", captcha_q=make_captcha())
        error = issue_otp(mobile)
        if error:
            flash(error)
            return render_template("apply.html", captcha_q=make_captcha())
        session.permanent = True
        session["apply_mobile"] = mobile
        return redirect(url_for("verify"))
    return render_template("apply.html", captcha_q=make_captcha())


def make_captcha():
    a, b = random.randint(1, 9), random.randint(1, 9)
    session["captcha_answer"] = a + b
    return "%d + %d" % (a, b)


@app.route("/verify", methods=["GET", "POST"])
def verify():
    mobile = session.get("apply_mobile")
    if not mobile:
        return redirect(url_for("apply"))
    if request.method == "POST":
        ok, message = check_otp(mobile, request.form.get("otp", ""))
        if ok:
            session["verified_mobile"] = mobile
            return redirect(url_for("form_step", step=1))
        flash(message)
        if "new OTP" in message:
            return redirect(url_for("apply"))
    return render_template("verify.html", mobile=mobile)


@app.route("/form/<int:step>", methods=["GET", "POST"])
def form_step(step):
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if step not in (1, 2, 3):
        abort(404)
    if request.method == "POST":
        data = session.get("form_data", {})
        for k, v in request.form.items():
            data[k] = v
        session["form_data"] = data
        if step < 3:
            return redirect(url_for("form_step", step=step + 1))
        return redirect(url_for("upload"))
    return render_template("form_step%d.html" % step,
                           data=session.get("form_data", {}), blocks=BLOCKS)


@app.route("/upload", methods=["GET", "POST"])
def upload():
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if request.method == "POST":
        f = request.files.get("document")
        if f is None or f.filename == "":
            flash("Please choose a file to upload (JPG, PNG or PDF, up to 5 MB).")
            return render_template("upload.html")
        error, path = store_age_proof(session["verified_mobile"], f.filename, f.read())
        if error:
            flash(error)
            return render_template("upload.html")
        session["doc_path"] = path
        return redirect(url_for("declaration"))
    return render_template("upload.html")


@app.route("/declaration", methods=["GET", "POST"])
def declaration():
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if request.method == "POST":
        return handle_submission()
    # Preview everything before the applicant commits.
    data = session.get("form_data", {})
    errors, _ = validate_application(data, session.get("doc_path", ""))
    return render_template("declaration.html", data=data, errors=errors,
                           doc_name=os.path.basename(session.get("doc_path", "") or ""))


def handle_submission():
    mobile = session.get("verified_mobile")
    data = session.get("form_data", {})
    errors, cleaned = validate_application(data, session.get("doc_path", ""))
    if errors:
        flash("Please correct the following before submitting: " + "; ".join(errors) + ".")
        return redirect(url_for("form_step", step=1))

    conn = get_db()
    cur = conn.cursor()
    try:
        new_id, app_no = create_application(cur, mobile, cleaned)
        conn.commit()
    except ActiveApplicationExists as e:
        conn.rollback()
        flash("%s. A pending application can be withdrawn from the status portal if "
              "you need to apply afresh." % str(e).capitalize())
        return redirect(url_for("index"))
    finally:
        cur.close(); conn.close()

    session.pop("form_data", None)
    session.pop("doc_path", None)
    session.pop("verified_mobile", None)
    # The applicant just proved ownership of this mobile by OTP, so let them
    # see their application and download the acknowledgment without a second login.
    session["logged_in"] = True
    session["portal_mobile"] = mobile
    send_sms(mobile, "Sewa Setu: application %s received. Track at the status portal "
                     "with mobile no. and password (DOB as DDMMYYYY)." % app_no)
    return render_template("confirmation.html", app_no=app_no, app_id=new_id)


@app.route("/assistant-upload/<token>", methods=["GET", "POST"])
def assistant_upload(token):
    """One-time age-proof upload link handed out by an assistant (see mcp_citizen.py).
    Works from a phone browser, or with: curl -F document=@aadhaar.jpg <link>"""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, mobile, path, link_expires_at FROM assistant_documents "
                "WHERE upload_token = %s FOR UPDATE", (token,))
    row = cur.fetchone()
    wants_json = request.method == "POST" and "text/html" not in request.headers.get("Accept", "")
    if not row or row[2] or row[3] < now_ist():
        conn.rollback(); cur.close(); conn.close()
        if wants_json:
            return {"uploaded": False, "message": "link expired or already used"}, 410
        return render_template("assistant_upload.html", expired=True), 410
    doc_id, mobile, _, _ = row
    if request.method == "POST":
        f = request.files.get("document")
        error, path = store_age_proof(mobile, f.filename if f else "", f.read() if f else b"")
        if error:
            conn.rollback(); cur.close(); conn.close()
            if wants_json:
                return {"uploaded": False, "message": error}, 400
            flash(error)
            return render_template("assistant_upload.html", masked_mobile="XXXXXX" + mobile[-4:])
        cur.execute("UPDATE assistant_documents SET path = %s, file_name = %s WHERE id = %s",
                    (path, (f.filename or "")[:200], doc_id))
        conn.commit(); cur.close(); conn.close()
        if wants_json:
            return {"uploaded": True, "document_id": doc_id}
        return render_template("assistant_upload.html", done=True)
    conn.rollback(); cur.close(); conn.close()
    return render_template("assistant_upload.html", masked_mobile="XXXXXX" + mobile[-4:])


def generate_acknowledgment(cur, app_id):
    cur.execute("SELECT application_no, applicant_name, mobile, dob, village, block, "
                "bank_account, ifsc, submitted_at, status FROM applications WHERE id = %s",
                (app_id,))
    row = cur.fetchone()
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "GOVERNMENT OF PURVANCHAL", ln=1, align="C")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, "Department of Social Welfare", ln=1, align="C")
    pdf.cell(0, 8, "Old Age Pension Scheme - Acknowledgment", ln=1, align="C")
    pdf.ln(4)
    # letterhead rules
    pdf.line(10, 12, 200, 12)
    pdf.line(10, 282, 200, 282)
    labels = ["Application No", "Applicant Name", "Mobile", "Date of Birth",
              "Village", "Block", "Bank Account", "IFSC", "Submitted At", "Status"]
    pdf.set_font("Helvetica", "", 10)
    for label, val in zip(labels, row):
        try:
            pdf.cell(60, 8, label, border=1)
            pdf.cell(0, 8, str(val), border=1, ln=1)
        except Exception:
            pdf.cell(0, 8, "?", border=1, ln=1)
    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(0, 5, "This is a computer generated acknowledgment. Processing SLA "
                         "as per the Purvanchal Right to Public Services Act applies.")
    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# Status portal (citizen login)
# ---------------------------------------------------------------------------

@app.route("/status", methods=["GET", "POST"])
def status_login():
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT password_hash FROM portal_users WHERE mobile = %s", (mobile,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if row and row[0] == hash_password(password):
            session["logged_in"] = True
            session["portal_mobile"] = mobile
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT id FROM applications WHERE mobile = %s "
                        "ORDER BY submitted_at DESC LIMIT 1", (mobile,))
            r = cur.fetchone()
            cur.close(); conn.close()
            if r:
                return redirect(url_for("view_application", app_id=r[0]))
            flash("No application found for this mobile number.")
            return redirect(url_for("status_login"))
        flash("Mobile number or password is incorrect. The password is your date of "
              "birth as DDMMYYYY.")
    return render_template("status_login.html")


@app.route("/application/<int:app_id>")
def view_application(app_id):
    if not session.get("logged_in"):
        flash("Please login to view application status.")
        return redirect(url_for("status_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT application_no, applicant_name, mobile, dob, village, block, "
                "bank_account, ifsc, status, submitted_at, decided_at "
                "FROM applications WHERE id = %s AND mobile = %s",
                (app_id, session.get("portal_mobile")))
    row = cur.fetchone()
    cur.close(); conn.close()
    if not row:
        abort(404)
    return render_template("application.html", a=row, app_id=app_id)


def withdraw_pending_application(cur, app_id, mobile, note=""):
    """Withdraw the applicant's own PENDING application. Returns its number, or None.
    The caller commits."""
    cur.execute("UPDATE applications SET status = 'WITHDRAWN', decided_at = %s, "
                "decided_by = 'APPLICANT' WHERE id = %s AND mobile = %s "
                "AND status = 'PENDING' RETURNING application_no",
                (now_ist(), app_id, mobile))
    row = cur.fetchone()
    if not row:
        return None
    write_audit(cur, app_id, "WITHDRAW", "applicant:%s" % mobile, note)
    return row[0]


@app.route("/application/<int:app_id>/withdraw", methods=["POST"])
def withdraw_application(app_id):
    """Applicant withdraws their own PENDING application so they can apply afresh."""
    if not session.get("logged_in") or not session.get("portal_mobile"):
        flash("Please login to manage your application.")
        return redirect(url_for("status_login"))
    mobile = session["portal_mobile"]
    conn = get_db()
    cur = conn.cursor()
    app_no = withdraw_pending_application(cur, app_id, mobile)
    if app_no:
        conn.commit()
        flash("Application %s has been withdrawn. You may submit a new application." % app_no)
    else:
        flash("Only a pending application can be withdrawn.")
    cur.close(); conn.close()
    return redirect(url_for("view_application", app_id=app_id))


@app.route("/ack/<int:app_id>.pdf")
def ack_pdf(app_id):
    if not session.get("admin"):
        conn0 = get_db(); c0 = conn0.cursor()
        c0.execute("SELECT 1 FROM applications WHERE id = %s AND mobile = %s",
                   (app_id, session.get("portal_mobile")))
        owned = c0.fetchone()
        c0.close(); conn0.close()
        if not owned:
            abort(403)
    path = os.path.join(UPLOAD_DIR, "ack", "%d.pdf" % app_id)
    if not os.path.exists(path):
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id FROM applications WHERE id = %s", (app_id,))
        if not cur.fetchone():
            cur.close(); conn.close()
            abort(404)
        data = generate_acknowledgment(cur, app_id)
        cur.close(); conn.close()
        return send_file(io.BytesIO(data), mimetype="application/pdf")
    return send_file(path, mimetype="application/pdf")


@app.route("/status/reset", methods=["GET", "POST"])
def reset_password():
    if request.method == "POST":
        mobile = request.form.get("mobile", "")
        conn = get_db()
        cur = conn.cursor()
        # fetch account for reset
        cur.execute("SELECT mobile FROM portal_users WHERE mobile = %s", (mobile,))
        row = cur.fetchone()
        if row:
            cur.execute("SELECT dob FROM applications WHERE mobile = %s LIMIT 1", (mobile,))
            r2 = cur.fetchone()
            if r2:
                newpass = r2[0].strftime("%d%m%Y")
                cur.execute("UPDATE portal_users SET password_hash = %s WHERE mobile = %s",
                            (hash_password(newpass), row[0]))
                conn.commit()
                send_sms(row[0], "Sewa Setu: your password has been reset to your "
                                 "date of birth (DDMMYYYY).")
        cur.close(); conn.close()
        flash("If the mobile number exists, the password has been reset and sent by SMS.")
    return render_template("reset.html")


# ---------------------------------------------------------------------------
# Officers and decisions
# ---------------------------------------------------------------------------

# Reasons an officer can record for a rejection. The same list is used by the
# admin pages and by any assistant acting for an officer.
REJECT_REASONS = {
    "UNDERAGE": "Applicant is below 60 years of age",
    "AGE_PROOF_MISSING": "Age proof missing or unreadable",
    "AGE_PROOF_MISMATCH": "Age proof does not match the details given",
    "NOT_RESIDENT": "Not a resident of this block",
    "ALREADY_PENSIONER": "Already receiving this pension",
    "BANK_DETAILS": "Bank account or IFSC wrong, or not in the applicant's name",
    "OTHER": "Other (explained in the note)",
}


def authenticate_officer(username, password):
    """Check an officer's login. Returns the officer as a dict, or None.

    The department administrator (ADMIN_USERNAME / ADMIN_PASSWORD) sees every
    block; named officers in the `officers` table see only their own blocks.
    """
    username = (username or "").strip()
    if not username or not password:
        return None
    if username == ADMIN_USERNAME:
        if ADMIN_PASSWORD and secrets.compare_digest(password, ADMIN_PASSWORD):
            return load_officer(username)
        return None
    officer = load_officer(username)
    if not officer:
        return None
    try:
        ok = check_password_hash(officer.pop("password_hash"), password)
    except ValueError:   # a hash this version cannot read: treat as a failed login
        app.logger.error("unreadable password hash for officer %s" % username)
        ok = False
    return officer if ok else None


def load_officer(username):
    """An officer by username (active only), or the administrator."""
    if username == ADMIN_USERNAME:
        return {"username": ADMIN_USERNAME, "full_name": "Department administrator",
                "blocks": list(BLOCKS), "superuser": True}
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT username, full_name, blocks, password_hash FROM officers "
                "WHERE username = %s AND active", (username,))
    row = cur.fetchone()
    cur.close(); conn.close()
    if not row:
        return None
    return {"username": row[0], "full_name": row[1], "blocks": list(row[2]),
            "password_hash": row[3], "superuser": False}


def decide_application(cur, app_id, officer, decision, reason_code="", note="",
                       channel_note=""):
    """Approve or reject one PENDING application for `officer`. Returns (ok, message).

    Rules, the same on every channel:
    - only a pending application, only in one of the officer's blocks;
    - a rejection needs a reason from REJECT_REASONS (OTHER needs a note);
    - an applicant who is under the minimum age today cannot be approved.
    Recorded against the officer's username, with the reason in the audit trail.
    The caller commits.
    """
    if decision not in ("APPROVED", "REJECTED"):
        return False, "decision must be APPROVED or REJECTED"
    note = (note or "").strip()[:300]
    reason_code = (reason_code or "").strip().upper()
    if decision == "REJECTED":
        if reason_code not in REJECT_REASONS:
            return False, ("a rejection needs a reason, one of: "
                           + ", ".join(REJECT_REASONS))
        if reason_code == "OTHER" and not note:
            return False, "explain the reason in the note when the reason is OTHER"
    else:
        reason_code = ""
    cur.execute("SELECT application_no, block, status, dob FROM applications "
                "WHERE id = %s FOR UPDATE", (app_id,))
    row = cur.fetchone()
    if not row:
        return False, "no such application"
    app_no, block, status, dob = row
    if block not in officer["blocks"]:
        return False, "application %s is in %s block, which is not one of your blocks" \
            % (app_no, block)
    if status != "PENDING":
        return False, "application %s is %s; only a pending application can be decided" \
            % (app_no, status)
    if decision == "APPROVED" and (dob is None or age_on(dob, now_ist().date()) < MIN_AGE):
        return False, ("application %s cannot be approved: the applicant is under %d "
                       "today" % (app_no, MIN_AGE))
    cur.execute("UPDATE applications SET status = %s, decided_at = %s, decided_by = %s "
                "WHERE id = %s", (decision, now_ist(), officer["username"], app_id))
    text = REJECT_REASONS[reason_code] if reason_code else ""
    if note:
        text = (text + ". " if text else "") + note
    if channel_note:
        text = (text + " " if text else "") + "(" + channel_note + ")"
    cur.execute("INSERT INTO audit_log (application_id, action, actor, note, at, reason_code) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (app_id, decision, "officer:%s" % officer["username"], text[:500], now_ist(),
                 reason_code or None))
    word = "approved" if decision == "APPROVED" else "rejected"
    sms = "Sewa Setu: your pension application %s has been %s." % (app_no, word)
    if reason_code:
        sms += " Reason: %s." % REJECT_REASONS[reason_code]
    cur.execute("SELECT mobile FROM applications WHERE id = %s", (app_id,))
    send_sms(cur.fetchone()[0], sms)
    return True, "Application %s %s." % (app_no, word)


# ---------------------------------------------------------------------------
# Admin pages (department administrator and block officers)
# ---------------------------------------------------------------------------

def current_officer():
    if not session.get("admin"):
        return None
    return {"username": session.get("admin_user"), "full_name": session.get("admin_name"),
            "blocks": session.get("admin_blocks") or [],
            "superuser": bool(session.get("admin_superuser"))}


@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        officer = authenticate_officer(request.form.get("username"),
                                       request.form.get("password"))
        if officer:
            session.clear()
            session["logged_in"] = True
            session["admin"] = True
            session["admin_user"] = officer["username"]
            session["admin_name"] = officer["full_name"]
            session["admin_blocks"] = officer["blocks"]
            session["admin_superuser"] = officer["superuser"]
            return redirect(url_for("admin_dashboard"))
        flash("Invalid credentials.")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin/dashboard")
def admin_dashboard():
    officer = current_officer()
    if not officer:
        return redirect(url_for("admin_login"))
    blocks = officer["blocks"]
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status, count(*) FROM applications WHERE block = ANY(%s) "
                "GROUP BY status", (blocks,))
    by_status = cur.fetchall()
    cur.execute("SELECT count(*) FROM applications WHERE status = 'PENDING' "
                "AND block = ANY(%s) AND submitted_at < %s",
                (blocks, now_ist() - timedelta(days=SLA_DAYS)))
    overdue = cur.fetchone()[0]
    cur.execute("SELECT block, count(*) FROM applications WHERE status = 'PENDING' "
                "AND block = ANY(%s) GROUP BY block ORDER BY count(*) DESC", (blocks,))
    by_block = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_dashboard.html", by_status=by_status,
                           overdue=overdue, by_block=by_block, sla=SLA_DAYS, officer=officer)


@app.route("/admin/applications")
def admin_list():
    officer = current_officer()
    if not officer:
        return redirect(url_for("admin_login"))
    status = request.args.get("status", "PENDING")
    mobile = request.args.get("mobile", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    conn = get_db()
    cur = conn.cursor()
    if mobile:
        cur.execute("SELECT id, application_no, applicant_name, mobile, block, status, "
                    "submitted_at FROM applications WHERE mobile = %s AND block = ANY(%s) "
                    "ORDER BY submitted_at ASC", (mobile, officer["blocks"]))
        status = "mobile %s" % mobile
    else:
        cur.execute("SELECT id, application_no, applicant_name, mobile, block, status, "
                    "submitted_at FROM applications WHERE status = %s AND block = ANY(%s) "
                    "ORDER BY submitted_at ASC LIMIT 50 OFFSET %s",
                    (status, officer["blocks"], (page - 1) * 50))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_list.html", rows=rows, status=status, page=page, mobile=mobile)


@app.route("/admin/application/<int:app_id>")
def admin_view(app_id):
    officer = current_officer()
    if not officer:
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT application_no, applicant_name, mobile, dob, gender, "
                "marital_status, village, block, bank_account, ifsc, doc_path, "
                "status, submitted_at, decided_at, decided_by, channel "
                "FROM applications WHERE id = %s AND block = ANY(%s)",
                (app_id, officer["blocks"]))
    row = cur.fetchone()
    if not row:
        cur.close(); conn.close()
        abort(404)
    cur.execute("SELECT at, action, actor, note FROM audit_log "
                "WHERE application_id = %s ORDER BY at ASC", (app_id,))
    audit = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_view.html", a=row, app_id=app_id, audit=audit,
                           reasons=REJECT_REASONS)


@app.route("/admin/document/<int:app_id>")
def admin_document(app_id):
    """The age-proof file of an application, for an officer of its block."""
    officer = current_officer()
    if not officer:
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT doc_path FROM applications WHERE id = %s AND block = ANY(%s)",
                (app_id, officer["blocks"]))
    row = cur.fetchone()
    cur.close(); conn.close()
    # Only files inside the upload folder, as the portal stored them.
    if not row or not row[0] or os.path.dirname(row[0]) != UPLOAD_DIR or not os.path.exists(row[0]):
        abort(404)
    ext = row[0].rsplit(".", 1)[-1].lower()
    types = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
    return send_file(row[0], mimetype=types.get(ext, "application/octet-stream"))


def _admin_decide(app_id, decision):
    officer = current_officer()
    if not officer:
        abort(403)
    conn = get_db()
    cur = conn.cursor()
    ok, message = decide_application(cur, app_id, officer, decision,
                                     request.form.get("reason_code", ""),
                                     request.form.get("note", ""))
    if ok:
        conn.commit()
    else:
        conn.rollback()
    cur.close(); conn.close()
    flash(message if ok else "Not saved: " + message + ".")
    return redirect(url_for("admin_view", app_id=app_id))


@app.route("/admin/approve/<int:app_id>", methods=["POST"])
def admin_approve(app_id):
    return _admin_decide(app_id, "APPROVED")


@app.route("/admin/reject/<int:app_id>", methods=["POST"])
def admin_reject(app_id):
    return _admin_decide(app_id, "REJECTED")


from oauth import oauth as _oauth_blueprint   # noqa: E402  (needs the definitions above)
app.register_blueprint(_oauth_blueprint)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=False)
