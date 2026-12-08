"""
Kisii University Staff Welfare and Merry-Go-Round Chama - Flask Backend
Connects to MongoDB Atlas and exposes REST APIs for members and admin.
"""

import calendar
import os
import re
from datetime import datetime, timezone
from functools import wraps

from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, g, jsonify, request, send_from_directory
from flask_cors import CORS
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.errors import PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

# Load environment variables from backend/.env
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

load_dotenv(os.path.join(BASE_DIR, ".env"))

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "kisii-welfare-chama-dev-secret")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB max upload
CORS(app, resources={r"/api/*": {"origins": "*"}})

# ---------------------------------------------------------------------------
# Business Rules & Constants
# ---------------------------------------------------------------------------
REGISTRATION_FEE = 2000          # KES 2,000 once
WELFARE_MONTHLY_FEE = 500        # KES 500 compulsory monthly for all members
MGR_MONTHLY_FEE = 1000           # KES 1,000 optional monthly for Merry-Go-Round
ALLOWED_PAYMENT_METHODS = {"M-Pesa", "Bank Transfer"}
ALLOWED_UPLOAD_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "txt"}

WELFARE_BENEFITS = {
    "Member Death": {
        "amount": 50000,
        "relationships": ["self"],
    },
    "Nuclear Family Death": {
        "amount": 30000,
        "relationships": ["spouse", "child", "parent"],
    },
    "Extended Family Death": {
        "amount": 15000,
        "relationships": ["sibling", "grandparent", "uncle", "aunt", "cousin", "in-law"],
    },
    "Member Serious Hospitalisation": {
        "amount": 20000,
        "relationships": ["self"],
    },
    "Nuclear Family Serious Hospitalisation": {
        "amount": 12000,
        "relationships": ["spouse", "child", "parent"],
    },
}

# ---------------------------------------------------------------------------
# MongoDB Atlas Connection & Collections
# ---------------------------------------------------------------------------
MONGO_URI = os.getenv("MONGO_URI", "")
DB_NAME = os.getenv("DB_NAME", "kisii_welfare_chama")

_client = None
_db = None
_db_initialized = False


def get_db():
    """Lazily initialize MongoDB Atlas client and ensure collections/admin exist."""
    global _client, _db, _db_initialized

    if not MONGO_URI or "<username>" in MONGO_URI or "<cluster>" in MONGO_URI:
        raise RuntimeError(
            "MONGO_URI is not configured in backend/.env. "
            "Please set a valid MongoDB Atlas connection string."
        )

    if _client is None:
        _client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000)
        _db = _client[DB_NAME]

    if not _db_initialized:
        # Ensure collections and helpful indexes exist
        _db["members"].create_index([("email", ASCENDING)], unique=True)
        _db["members"].create_index([("staff_id", ASCENDING)], unique=True)
        _db["payments"].create_index([("created_at", DESCENDING)])
        _db["contributions"].create_index([("member_id", ASCENDING), ("month", ASCENDING)])
        _db["welfare_requests"].create_index([("created_at", DESCENDING)])
        _db["merry_go_round"].create_index([("paid_at", DESCENDING)])
        _db["meetings"].create_index([("date", DESCENDING)])

        seed_default_admin(_db)
        _db_initialized = True

    return _db


def get_chama_settings(db):
    """Return dynamic chama settings & welfare amounts from DB, falling back to defaults."""
    try:
        saved = db["settings"].find_one({"_id": "chama_settings"})
    except Exception:
        saved = None

    benefits = {
        k: {"amount": v["amount"], "relationships": list(v["relationships"])}
        for k, v in WELFARE_BENEFITS.items()
    }
    if saved and isinstance(saved.get("welfare_benefits"), dict):
        for k, v in saved["welfare_benefits"].items():
            if k in benefits and isinstance(v, dict) and isinstance(v.get("amount"), int) and v["amount"] > 0:
                benefits[k]["amount"] = v["amount"]

    return {
        "registration_fee": (saved or {}).get("registration_fee", REGISTRATION_FEE),
        "welfare_monthly_fee": (saved or {}).get("welfare_monthly_fee", WELFARE_MONTHLY_FEE),
        "merry_go_round_monthly_fee": (saved or {}).get("merry_go_round_monthly_fee", MGR_MONTHLY_FEE),
        "welfare_benefits": benefits,
    }


def seed_default_admin(db):
    """Create a default Admin account from .env if no admin exists yet."""
    admin_email = os.getenv("ADMIN_EMAIL", "admin@kisiiuniversity.ac.ke").strip().lower()
    existing_admin = db["members"].find_one({"role": "admin"})
    if existing_admin:
        return

    admin_password = os.getenv("ADMIN_PASSWORD", "Admin@Kisii2026")
    admin_doc = {
        "member_number": "ADMIN-001",
        "full_name": os.getenv("ADMIN_NAME", "System Administrator"),
        "staff_id": os.getenv("ADMIN_STAFF_ID", "KU-ADMIN-001"),
        "department": "Welfare & Chama Administration",
        "phone": "0700000000",
        "email": admin_email,
        "date_joined_university": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "next_of_kin": {
            "name": "Kisii University HR",
            "relationship": "Office",
            "phone": "0700000000",
        },
        "password_hash": generate_password_hash(admin_password),
        "role": "admin",
        "status": "Active",
        "is_approved": True,
        "registration_paid": True,
        "merry_go_round_opt_in": False,
        "merry_go_round_joined_at": None,
        "created_at": datetime.now(timezone.utc),
        "approved_at": datetime.now(timezone.utc),
    }
    db["members"].insert_one(admin_doc)


# ---------------------------------------------------------------------------
# Serialization & Utility Helpers
# ---------------------------------------------------------------------------
def utc_now():
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def serialize_value(val):
    """Recursively convert ObjectId and datetime objects for JSON responses."""
    if isinstance(val, ObjectId):
        return str(val)
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, list):
        return [serialize_value(item) for item in val]
    if isinstance(val, dict):
        return {k: serialize_value(v) for k, v in val.items() if k != "password_hash"}
    return val


def serialize_doc(doc):
    """Serialize a single MongoDB document safely."""
    if not doc:
        return None
    return serialize_value(doc)


def parse_object_id(raw_id):
    """Validate and convert string ID to BSON ObjectId."""
    try:
        return ObjectId(raw_id)
    except Exception:
        return None


def allowed_file(filename):
    """Check if uploaded filename has an allowed extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_UPLOAD_EXTENSIONS


def save_uploaded_file(file_storage, prefix="doc"):
    """Persist an uploaded file safely inside backend/uploads and return its relative URL."""
    if not file_storage or not file_storage.filename:
        return None, "No file provided."
    if not allowed_file(file_storage.filename):
        return None, f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}"

    safe_name = secure_filename(file_storage.filename)
    timestamp = utc_now().strftime("%Y%m%d%H%M%S%f")
    final_name = f"{prefix}_{timestamp}_{safe_name}"
    file_storage.save(os.path.join(UPLOAD_DIR, final_name))
    return f"/api/uploads/{final_name}", None


def get_last_sunday(year, month):
    """Compute the Last Sunday of a given year and month as YYYY-MM-DD."""
    cal = calendar.monthcalendar(year, month)
    # calendar.SUNDAY is 6 (Monday=0 .. Sunday=6)
    last_sunday_day = max(week[calendar.SUNDAY] for week in cal if week[calendar.SUNDAY] != 0)
    return f"{year:04d}-{month:02d}-{last_sunday_day:02d}"


def generate_next_member_number(db):
    """Auto-generate sequential member number formatted as WEL-001, WEL-002, etc."""
    docs = db["members"].find(
        {"member_number": {"$regex": r"^WEL-\d+$"}},
        {"member_number": 1},
    )
    max_num = 0
    for doc in docs:
        match = re.match(r"^WEL-(\d+)$", doc.get("member_number", ""))
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"WEL-{max_num + 1:03d}"


def validate_payment_fields(db, method, transaction_code):
    """
    Enforce payment rules:
    - Only M-Pesa or Bank Transfer (no cash)
    - Non-empty unique transaction code (among non-rejected payments)
    """
    method_clean = (method or "").strip()
    if method_clean not in ALLOWED_PAYMENT_METHODS:
        return None, None, "Only M-Pesa and Bank Transfer are accepted. Cash payments are not allowed."

    code_clean = re.sub(r"\s+", "", (transaction_code or "").strip()).upper()
    if len(code_clean) < 4:
        return None, None, "Please enter a valid M-Pesa or Bank Transfer transaction code (min 4 characters)."

    duplicate = db["payments"].find_one({
        "transaction_code": code_clean,
        "status": {"$ne": "Rejected"},
    })
    if duplicate:
        return None, None, f"Transaction code '{code_clean}' has already been submitted."

    return method_clean, code_clean, None


# ---------------------------------------------------------------------------
# Token Authentication & Authorization Decorators
# ---------------------------------------------------------------------------
def get_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="kisii-chama-auth")


def generate_auth_token(member):
    """Create a signed token encoding member ID and role."""
    return get_serializer().dumps({
        "user_id": str(member["_id"]),
        "role": member.get("role", "member"),
    })


def verify_auth_token(token, max_age=60 * 60 * 24 * 7):
    """Decode token (valid for 7 days by default)."""
    return get_serializer().loads(token, max_age=max_age)


def login_required(fn):
    """Require valid Bearer token in Authorization header."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Authentication required."}), 401

        token = auth_header.split(" ", 1)[1].strip()
        try:
            payload = verify_auth_token(token)
        except SignatureExpired:
            return jsonify({"error": "Session expired. Please log in again."}), 401
        except BadSignature:
            return jsonify({"error": "Invalid authentication token."}), 401

        db = get_db()
        user_id = parse_object_id(payload.get("user_id"))
        user = db["members"].find_one({"_id": user_id}) if user_id else None
        if not user:
            return jsonify({"error": "Account no longer exists."}), 401

        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def active_member_required(fn):
    """Require logged-in user whose account status is Active."""
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if g.current_user.get("role") != "admin" and g.current_user.get("status") != "Active":
            return jsonify({
                "error": "Your account is still Pending admin approval and registration payment confirmation."
            }), 403
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    """Restrict route strictly to Admin role."""
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if g.current_user.get("role") != "admin":
            return jsonify({"error": "Admin privileges required for this action."}), 403
        return fn(*args, **kwargs)

    return wrapper


# ---------------------------------------------------------------------------
# Merry-Go-Round FIFO Queue Helper
# ---------------------------------------------------------------------------
def compute_mgr_queue(db):
    """
    Build the FIFO Merry-Go-Round queue sorted by join date.
    Determines the current cycle and picks the next unpaid participant.
    """
    participants = list(
        db["members"].find({
            "role": "member",
            "status": "Active",
            "merry_go_round_opt_in": True,
        }).sort([
            ("merry_go_round_joined_at", ASCENDING),
            ("created_at", ASCENDING),
        ])
    )

    payouts = list(db["merry_go_round"].find().sort("paid_at", DESCENDING))
    if not participants:
        return {
            "cycle_number": 1,
            "total_participants": 0,
            "expected_pot": 0,
            "next_recipient": None,
            "queue": [],
            "payout_history": serialize_doc(payouts),
        }

    # Determine highest cycle recorded so far
    highest_cycle = max((p.get("cycle_number", 1) for p in payouts), default=1)
    paid_in_cycle = {
        str(p["member_id"])
        for p in payouts
        if p.get("cycle_number", 1) == highest_cycle and p.get("status") == "Paid"
    }

    participant_ids = {str(m["_id"]) for m in participants}
    unpaid_in_cycle = [m for m in participants if str(m["_id"]) not in paid_in_cycle]

    # If every current participant has been paid in this cycle, advance to next cycle
    if not unpaid_in_cycle and participant_ids:
        current_cycle = highest_cycle + 1
        paid_in_cycle = set()
        unpaid_in_cycle = participants
    else:
        current_cycle = highest_cycle

    next_recipient_doc = unpaid_in_cycle[0] if unpaid_in_cycle else None
    queue_items = []
    for idx, member in enumerate(participants, start=1):
        m_id = str(member["_id"])
        is_paid = m_id in paid_in_cycle
        is_next = next_recipient_doc is not None and m_id == str(next_recipient_doc["_id"])
        queue_items.append({
            "position": idx,
            "member_id": m_id,
            "member_number": member.get("member_number"),
            "full_name": member.get("full_name"),
            "department": member.get("department"),
            "phone": member.get("phone"),
            "joined_at": serialize_value(member.get("merry_go_round_joined_at") or member.get("created_at")),
            "paid_in_current_cycle": is_paid,
            "is_next": is_next,
        })

    settings = get_chama_settings(db)
    mgr_fee = settings["merry_go_round_monthly_fee"]

    return {
        "cycle_number": current_cycle,
        "total_participants": len(participants),
        "expected_pot": mgr_fee * len(participants),
        "next_recipient": serialize_doc(next_recipient_doc),
        "queue": queue_items,
        "payout_history": serialize_doc(payouts),
    }


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------
@app.errorhandler(RuntimeError)
def handle_runtime_error(err):
    return jsonify({"error": str(err)}), 500


@app.errorhandler(PyMongoError)
def handle_mongo_error(err):
    return jsonify({"error": f"Database error: {str(err)}"}), 500


# ---------------------------------------------------------------------------
# Frontend Static Routes & System Config
# ---------------------------------------------------------------------------
@app.route("/")
def serve_index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:filename>")
def serve_frontend_files(filename):
    target = os.path.join(FRONTEND_DIR, filename)
    if os.path.isfile(target):
        return send_from_directory(FRONTEND_DIR, filename)
    return jsonify({"error": "Resource not found."}), 404


@app.route("/api/uploads/<path:filename>")
def serve_uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/api/health", methods=["GET"])
def health_check():
    try:
        db = get_db()
        db.command("ping")
        return jsonify({"status": "ok", "database": DB_NAME})
    except Exception as exc:
        return jsonify({"status": "degraded", "error": str(exc)}), 500


@app.route("/api/config/rules", methods=["GET"])
def get_rules():
    """Return official chama rules, live welfare amounts, fees, and Next Meeting preview."""
    now = utc_now()
    next_last_sunday = get_last_sunday(now.year, now.month)

    settings = {
        "registration_fee": REGISTRATION_FEE,
        "welfare_monthly_fee": WELFARE_MONTHLY_FEE,
        "merry_go_round_monthly_fee": MGR_MONTHLY_FEE,
        "welfare_benefits": WELFARE_BENEFITS,
    }
    next_meeting = None
    try:
        db = get_db()
        settings = get_chama_settings(db)
        today_str = now.strftime("%Y-%m-%d")
        upcoming = list(db["meetings"].find({"date": {"$gte": today_str}}).sort("date", ASCENDING))
        chosen = upcoming[0] if upcoming else db["meetings"].find_one(sort=[("date", DESCENDING)])
        if chosen:
            next_meeting = {
                "title": chosen.get("title"),
                "date": chosen.get("date"),
                "time": chosen.get("time"),
                "platform": chosen.get("platform"),
                "agenda": chosen.get("agenda"),
            }
    except Exception:
        pass

    return jsonify({
        "registration_fee": settings["registration_fee"],
        "welfare_monthly_fee": settings["welfare_monthly_fee"],
        "merry_go_round_monthly_fee": settings["merry_go_round_monthly_fee"],
        "allowed_payment_methods": sorted(ALLOWED_PAYMENT_METHODS),
        "welfare_benefits": settings["welfare_benefits"],
        "current_month_last_sunday": next_last_sunday,
        "next_meeting": next_meeting,
    })


# ---------------------------------------------------------------------------
# Auth & Member Registration Routes
# ---------------------------------------------------------------------------
@app.route("/api/register", methods=["POST"])
def register_member():
    """
    Register new Kisii University staff member.
    Creates member as Pending and logs KES 2,000 registration payment for Admin verification.
    """
    db = get_db()
    data = request.get_json(silent=True) or {}

    required = [
        "full_name",
        "staff_id",
        "department",
        "phone",
        "email",
        "date_joined_university",
        "password",
        "payment_method",
        "transaction_code",
    ]
    missing = [field for field in required if not str(data.get(field, "")).strip()]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    # Support either structured next_of_kin object or flat fields
    nok_raw = data.get("next_of_kin")
    if isinstance(nok_raw, dict):
        next_of_kin = {
            "name": str(nok_raw.get("name", "")).strip(),
            "relationship": str(nok_raw.get("relationship", "")).strip(),
            "phone": str(nok_raw.get("phone", "")).strip(),
        }
    else:
        next_of_kin = {
            "name": str(data.get("next_of_kin_name") or nok_raw or "").strip(),
            "relationship": str(data.get("next_of_kin_relationship", "")).strip(),
            "phone": str(data.get("next_of_kin_phone", "")).strip(),
        }

    if not next_of_kin["name"]:
        return jsonify({"error": "Next of Kin details are required."}), 400

    email = data["email"].strip().lower()
    staff_id = data["staff_id"].strip().upper()

    if len(data["password"]) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400

    if db["members"].find_one({"email": email}):
        return jsonify({"error": "A member with this email is already registered."}), 409

    if db["members"].find_one({"staff_id": staff_id}):
        return jsonify({"error": "A member with this Staff ID is already registered."}), 409

    method_clean, code_clean, pay_err = validate_payment_fields(
        db, data.get("payment_method"), data.get("transaction_code")
    )
    if pay_err:
        return jsonify({"error": pay_err}), 400

    mgr_opt_in = bool(data.get("merry_go_round_opt_in", False))
    now = utc_now()

    member_doc = {
        "member_number": None,  # Auto-generated as WEL-001 when Admin approves
        "full_name": data["full_name"].strip(),
        "staff_id": staff_id,
        "department": data["department"].strip(),
        "phone": data["phone"].strip(),
        "email": email,
        "date_joined_university": data["date_joined_university"].strip(),
        "next_of_kin": next_of_kin,
        "password_hash": generate_password_hash(data["password"]),
        "role": "member",
        "status": "Pending",  # Stays Pending until Admin approves & confirms payment
        "is_approved": False,
        "registration_paid": False,
        "merry_go_round_opt_in": mgr_opt_in,
        "merry_go_round_joined_at": now if mgr_opt_in else None,
        "created_at": now,
        "approved_at": None,
    }
    member_result = db["members"].insert_one(member_doc)
    member_id = member_result.inserted_id

    # Record KES 2,000 Registration Fee payment
    reg_fee = get_chama_settings(db)["registration_fee"]
    payment_doc = {
        "member_id": member_id,
        "member_number": None,
        "member_name": member_doc["full_name"],
        "staff_id": staff_id,
        "type": "registration",
        "description": "One-time Chama Registration Fee",
        "month": now.strftime("%Y-%m"),
        "amount": reg_fee,
        "method": method_clean,
        "transaction_code": code_clean,
        "status": "Pending",
        "admin_remarks": "",
        "created_at": now,
        "confirmed_at": None,
        "confirmed_by": None,
    }
    db["payments"].insert_one(payment_doc)

    member_doc["_id"] = member_id
    return jsonify({
        "message": (
            "Registration submitted successfully! Your account is Pending until Admin "
            "confirms your KES 2,000 registration payment and approves your membership."
        ),
        "member": serialize_doc(member_doc),
    }), 201


@app.route("/api/login", methods=["POST"])
def login():
    """Authenticate a member or admin by email, Staff ID, or Member Number."""
    db = get_db()
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier") or data.get("email") or "").strip()
    password = str(data.get("password") or "")

    if not identifier or not password:
        return jsonify({"error": "Please enter your Email/Staff ID/Member No. and password."}), 400

    member = db["members"].find_one({
        "$or": [
            {"email": identifier.lower()},
            {"staff_id": identifier.upper()},
            {"member_number": identifier.upper()},
        ]
    })

    if not member or not check_password_hash(member.get("password_hash", ""), password):
        return jsonify({"error": "Invalid login credentials."}), 401

    if member.get("status") == "Rejected":
        return jsonify({"error": "Your membership application was rejected. Please contact the Admin."}), 403

    token = generate_auth_token(member)
    return jsonify({
        "message": "Login successful.",
        "token": token,
        "user": serialize_doc(member),
    })


@app.route("/api/me", methods=["GET"])
@login_required
def get_my_profile():
    """Return current user profile, registration payment status, and personal totals."""
    db = get_db()
    user = g.current_user
    user_id = user["_id"]

    reg_payment = db["payments"].find_one(
        {"member_id": user_id, "type": "registration"},
        sort=[("created_at", DESCENDING)],
    )
    confirmed_welfare = list(
        db["contributions"].find({"member_id": user_id, "category": "welfare", "status": "Confirmed"})
    )
    confirmed_mgr = list(
        db["contributions"].find({"member_id": user_id, "category": "merry_go_round", "status": "Confirmed"})
    )
    welfare_claims = list(db["welfare_requests"].find({"member_id": user_id}))

    return jsonify({
        "user": serialize_doc(user),
        "registration_payment": serialize_doc(reg_payment),
        "stats": {
            "total_welfare_contributed": sum(c.get("amount", 0) for c in confirmed_welfare),
            "total_mgr_contributed": sum(c.get("amount", 0) for c in confirmed_mgr),
            "welfare_months_count": len(confirmed_welfare),
            "mgr_months_count": len(confirmed_mgr),
            "welfare_requests_count": len(welfare_claims),
        },
    })


# ---------------------------------------------------------------------------
# Contributions & Payments (Member)
# ---------------------------------------------------------------------------
@app.route("/api/contribute", methods=["POST"])
@active_member_required
def submit_contribution():
    """
    Submit monthly contribution:
    - welfare: KES 500 (compulsory for all active members)
    - merry_go_round: KES 1,000 (optional, only for opted-in members)
    Only M-Pesa and Bank Transfer are accepted.
    """
    db = get_db()
    user = g.current_user
    data = request.get_json(silent=True) or {}

    category = str(data.get("category", "")).strip().lower()
    month = str(data.get("month", "")).strip()

    if category not in {"welfare", "merry_go_round"}:
        return jsonify({"error": "Contribution category must be 'welfare' or 'merry_go_round'."}), 400

    if not re.match(r"^\d{4}-\d{2}$", month):
        return jsonify({"error": "Month must be in YYYY-MM format (e.g. 2026-12)."}), 400

    if category == "merry_go_round" and not user.get("merry_go_round_opt_in"):
        return jsonify({"error": "You must opt in to the Merry-Go-Round before making MGR contributions."}), 400

    # Prevent duplicate pending/confirmed contribution for the same month & category
    existing = db["contributions"].find_one({
        "member_id": user["_id"],
        "category": category,
        "month": month,
        "status": {"$in": ["Pending", "Confirmed"]},
    })
    if existing:
        return jsonify({
            "error": f"You already have a {existing['status']} {category.replace('_', ' ')} contribution for {month}."
        }), 409

    method_clean, code_clean, pay_err = validate_payment_fields(
        db, data.get("payment_method"), data.get("transaction_code")
    )
    if pay_err:
        return jsonify({"error": pay_err}), 400

    settings = get_chama_settings(db)
    amount = settings["welfare_monthly_fee"] if category == "welfare" else settings["merry_go_round_monthly_fee"]
    now = utc_now()

    payment_doc = {
        "member_id": user["_id"],
        "member_number": user.get("member_number"),
        "member_name": user.get("full_name"),
        "staff_id": user.get("staff_id"),
        "type": category,
        "description": f"{'Monthly Welfare' if category == 'welfare' else 'Merry-Go-Round'} Contribution ({month})",
        "month": month,
        "amount": amount,
        "method": method_clean,
        "transaction_code": code_clean,
        "status": "Pending",
        "admin_remarks": "",
        "created_at": now,
        "confirmed_at": None,
        "confirmed_by": None,
    }
    pay_res = db["payments"].insert_one(payment_doc)

    contrib_doc = {
        "member_id": user["_id"],
        "member_number": user.get("member_number"),
        "member_name": user.get("full_name"),
        "payment_id": pay_res.inserted_id,
        "category": category,
        "month": month,
        "amount": amount,
        "method": method_clean,
        "transaction_code": code_clean,
        "status": "Pending",
        "created_at": now,
        "confirmed_at": None,
    }
    contrib_res = db["contributions"].insert_one(contrib_doc)

    contrib_doc["_id"] = contrib_res.inserted_id
    return jsonify({
        "message": f"Contribution of KES {amount:,} for {month} submitted and awaiting Admin confirmation.",
        "contribution": serialize_doc(contrib_doc),
    }), 201


@app.route("/api/contributions", methods=["GET"])
@login_required
def list_contributions():
    """List member's own contributions (or all for Admin)."""
    db = get_db()
    query = {} if (g.current_user.get("role") == "admin" and request.args.get("all") == "true") else {
        "member_id": g.current_user["_id"]
    }
    docs = list(db["contributions"].find(query).sort("created_at", DESCENDING))
    return jsonify({"contributions": serialize_doc(docs)})


@app.route("/api/payments", methods=["GET"])
@login_required
def list_my_payments():
    """List current user's payment submissions."""
    db = get_db()
    docs = list(db["payments"].find({"member_id": g.current_user["_id"]}).sort("created_at", DESCENDING))
    return jsonify({"payments": serialize_doc(docs)})


# ---------------------------------------------------------------------------
# Merry-Go-Round Routes
# ---------------------------------------------------------------------------
@app.route("/api/merry-go-round", methods=["GET"])
@login_required
def get_merry_go_round_status():
    """Return FIFO Merry-Go-Round queue, next recipient, and payout history."""
    db = get_db()
    return jsonify(compute_mgr_queue(db))


@app.route("/api/merry-go-round/opt-in", methods=["POST"])
@active_member_required
def toggle_merry_go_round():
    """Allow an active member to opt in or opt out of the optional Merry-Go-Round."""
    db = get_db()
    user = g.current_user
    data = request.get_json(silent=True) or {}
    opt_in = bool(data.get("opt_in", True))

    update_fields = {"merry_go_round_opt_in": opt_in}
    if opt_in:
        # Preserve original join date if already set, otherwise set now for FIFO queue
        if not user.get("merry_go_round_joined_at"):
            update_fields["merry_go_round_joined_at"] = utc_now()
    else:
        update_fields["merry_go_round_joined_at"] = None

    db["members"].update_one({"_id": user["_id"]}, {"$set": update_fields})
    updated_user = db["members"].find_one({"_id": user["_id"]})

    return jsonify({
        "message": "You have opted IN to the Merry-Go-Round (KES 1,000/month)." if opt_in else "You have opted OUT of the Merry-Go-Round.",
        "user": serialize_doc(updated_user),
        "merry_go_round": compute_mgr_queue(db),
    })


# ---------------------------------------------------------------------------
# Welfare Benefits Routes
# ---------------------------------------------------------------------------
@app.route("/api/welfare/apply", methods=["POST"])
@active_member_required
def apply_welfare_benefit():
    """
    Submit an online welfare claim.
    Supports multipart/form-data (with proof file) or JSON (with proof_reference).
    Amount is auto-calculated strictly on the server from WELFARE_BENEFITS.
    """
    db = get_db()
    user = g.current_user

    if request.content_type and "multipart/form-data" in request.content_type:
        form = request.form
        benefit_type = str(form.get("benefit_type", "")).strip()
        relationship = str(form.get("relationship", "")).strip().lower()
        affected_person_name = str(form.get("affected_person_name", "")).strip()
        description = str(form.get("description", "")).strip()
        proof_reference = str(form.get("proof_reference", "")).strip()
        proof_file = request.files.get("proof_file")
    else:
        data = request.get_json(silent=True) or {}
        benefit_type = str(data.get("benefit_type", "")).strip()
        relationship = str(data.get("relationship", "")).strip().lower()
        affected_person_name = str(data.get("affected_person_name", "")).strip()
        description = str(data.get("description", "")).strip()
        proof_reference = str(data.get("proof_reference", "")).strip()
        proof_file = None

    benefits = get_chama_settings(db)["welfare_benefits"]
    if benefit_type not in benefits:
        return jsonify({
            "error": f"Invalid benefit type. Choose one of: {', '.join(benefits.keys())}"
        }), 400

    rule = benefits[benefit_type]
    if relationship not in rule["relationships"]:
        return jsonify({
            "error": (
                f"Invalid relationship '{relationship}' for {benefit_type}. "
                f"Allowed: {', '.join(rule['relationships'])}"
            )
        }), 400

    proof_url = None
    if proof_file and proof_file.filename:
        proof_url, upload_err = save_uploaded_file(proof_file, prefix="welfare_proof")
        if upload_err:
            return jsonify({"error": upload_err}), 400

    if not proof_url and not proof_reference:
        return jsonify({"error": "Please upload a proof document or provide a proof reference/link."}), 400

    # Auto-calculate official benefit amount
    calculated_amount = rule["amount"]
    now = utc_now()

    welfare_doc = {
        "member_id": user["_id"],
        "member_number": user.get("member_number"),
        "member_name": user.get("full_name"),
        "department": user.get("department"),
        "phone": user.get("phone"),
        "benefit_type": benefit_type,
        "relationship": relationship,
        "affected_person_name": affected_person_name or user.get("full_name"),
        "description": description,
        "proof_url": proof_url,
        "proof_reference": proof_reference,
        "amount": calculated_amount,
        "status": "Pending",
        "admin_notes": "",
        "payout_method": None,
        "payout_transaction_code": None,
        "created_at": now,
        "reviewed_at": None,
        "reviewed_by": None,
    }
    res = db["welfare_requests"].insert_one(welfare_doc)
    welfare_doc["_id"] = res.inserted_id

    return jsonify({
        "message": f"Welfare application submitted for KES {calculated_amount:,}. Awaiting Admin approval.",
        "welfare_request": serialize_doc(welfare_doc),
    }), 201


@app.route("/api/welfare", methods=["GET"])
@login_required
def list_welfare_requests():
    """List current user's welfare applications (or all if Admin)."""
    db = get_db()
    if g.current_user.get("role") == "admin" and request.args.get("all") == "true":
        docs = list(db["welfare_requests"].find().sort("created_at", DESCENDING))
    else:
        docs = list(
            db["welfare_requests"].find({"member_id": g.current_user["_id"]}).sort("created_at", DESCENDING)
        )
    return jsonify({"welfare_requests": serialize_doc(docs)})


# ---------------------------------------------------------------------------
# Meetings Routes (Member + Shared)
# ---------------------------------------------------------------------------
@app.route("/api/meetings/last-sunday", methods=["GET"])
@login_required
def preview_last_sunday():
    """Return the auto-calculated Last Sunday date for a given year & month."""
    now = utc_now()
    try:
        year = int(request.args.get("year", now.year))
        month = int(request.args.get("month", now.month))
        if not (1 <= month <= 12):
            raise ValueError
    except ValueError:
        return jsonify({"error": "Invalid year or month."}), 400

    return jsonify({
        "year": year,
        "month": month,
        "date": get_last_sunday(year, month),
    })


@app.route("/api/meetings", methods=["GET"])
@login_required
def list_meetings():
    """Return all monthly online meetings with current member's attendance/apology state."""
    db = get_db()
    user_id_str = str(g.current_user["_id"])
    meetings = list(db["meetings"].find().sort("date", DESCENDING))

    formatted = []
    for m in meetings:
        item = serialize_doc(m)
        attendance_list = item.get("attendance", [])
        my_rsvp = next((a for a in attendance_list if a.get("member_id") == user_id_str), None)
        item["my_rsvp"] = my_rsvp
        item["attending_count"] = sum(1 for a in attendance_list if a.get("status") == "Attending")
        item["apology_count"] = sum(1 for a in attendance_list if a.get("status") == "Apology")
        formatted.append(item)

    return jsonify({"meetings": formatted})


@app.route("/api/meetings/<meeting_id>/rsvp", methods=["POST"])
@active_member_required
def submit_meeting_rsvp(meeting_id):
    """Allow an active member to mark attendance or send an apology online."""
    db = get_db()
    m_obj_id = parse_object_id(meeting_id)
    if not m_obj_id:
        return jsonify({"error": "Invalid meeting ID."}), 400

    meeting = db["meetings"].find_one({"_id": m_obj_id})
    if not meeting:
        return jsonify({"error": "Meeting not found."}), 404

    data = request.get_json(silent=True) or {}
    rsvp_status = str(data.get("status", "")).strip()
    apology_reason = str(data.get("apology_reason", "")).strip()

    if rsvp_status not in {"Attending", "Apology"}:
        return jsonify({"error": "Status must be 'Attending' or 'Apology'."}), 400

    if rsvp_status == "Apology" and not apology_reason:
        return jsonify({"error": "Please provide a reason for your apology."}), 400

    user = g.current_user
    user_id_str = str(user["_id"])
    rsvp_entry = {
        "member_id": user_id_str,
        "member_number": user.get("member_number"),
        "member_name": user.get("full_name"),
        "status": rsvp_status,
        "apology_reason": apology_reason if rsvp_status == "Apology" else "",
        "updated_at": utc_now(),
    }

    # Replace existing RSVP for this member if present, then push updated entry
    db["meetings"].update_one(
        {"_id": m_obj_id},
        {"$pull": {"attendance": {"member_id": user_id_str}}},
    )
    db["meetings"].update_one(
        {"_id": m_obj_id},
        {"$push": {"attendance": rsvp_entry}},
    )

    return jsonify({
        "message": f"Meeting response saved: {rsvp_status}.",
        "rsvp": serialize_doc(rsvp_entry),
    })


# ---------------------------------------------------------------------------
# Admin-Only Routes
# ---------------------------------------------------------------------------
@app.route("/api/admin/overview", methods=["GET"])
@admin_required
def admin_overview():
    """Return high-level administrative metrics for the Admin dashboard."""
    db = get_db()
    total_members = db["members"].count_documents({"role": "member"})
    active_members = db["members"].count_documents({"role": "member", "status": "Active"})
    pending_members = db["members"].count_documents({"role": "member", "status": "Pending"})
    pending_payments = db["payments"].count_documents({"status": "Pending"})
    pending_welfare = db["welfare_requests"].count_documents({"status": "Pending"})

    confirmed_payments = list(db["payments"].find({"status": "Confirmed"}))
    reg_total = sum(p.get("amount", 0) for p in confirmed_payments if p.get("type") == "registration")
    welfare_total = sum(p.get("amount", 0) for p in confirmed_payments if p.get("type") == "welfare")
    mgr_total = sum(p.get("amount", 0) for p in confirmed_payments if p.get("type") == "merry_go_round")

    approved_welfare = list(db["welfare_requests"].find({"status": "Approved"}))
    welfare_disbursed = sum(w.get("amount", 0) for w in approved_welfare)

    mgr_state = compute_mgr_queue(db)

    return jsonify({
        "total_members": total_members,
        "active_members": active_members,
        "pending_members": pending_members,
        "pending_payments": pending_payments,
        "pending_welfare": pending_welfare,
        "funds": {
            "registration_collected": reg_total,
            "welfare_collected": welfare_total,
            "welfare_disbursed": welfare_disbursed,
            "welfare_balance": reg_total + welfare_total - welfare_disbursed,
            "merry_go_round_collected": mgr_total,
        },
        "mgr_next_recipient": mgr_state.get("next_recipient"),
        "mgr_cycle": mgr_state.get("cycle_number"),
    })


@app.route("/api/admin/members", methods=["GET"])
@admin_required
def admin_list_members():
    """List all staff members along with their registration payment status."""
    db = get_db()
    members = list(db["members"].find({"role": "member"}).sort("created_at", DESCENDING))
    reg_payments = {
        str(p["member_id"]): p
        for p in db["payments"].find({"type": "registration"})
    }

    enriched = []
    for m in members:
        item = serialize_doc(m)
        pay = reg_payments.get(str(m["_id"]))
        item["registration_payment"] = serialize_doc(pay)
        enriched.append(item)

    return jsonify({"members": enriched})


@app.route("/api/admin/members/<member_id>/approve", methods=["POST"])
@admin_required
def admin_approve_member(member_id):
    """
    Approve a registered staff member and auto-generate Member Number (WEL-001).
    Account becomes Active once both member approval and KES 2,000 registration payment are confirmed.
    """
    db = get_db()
    m_obj_id = parse_object_id(member_id)
    if not m_obj_id:
        return jsonify({"error": "Invalid member ID."}), 400

    member = db["members"].find_one({"_id": m_obj_id, "role": "member"})
    if not member:
        return jsonify({"error": "Member not found."}), 404

    member_number = member.get("member_number") or generate_next_member_number(db)
    reg_payment = db["payments"].find_one({"member_id": m_obj_id, "type": "registration"})
    payment_confirmed = member.get("registration_paid", False) or (
        reg_payment is not None and reg_payment.get("status") == "Confirmed"
    )

    new_status = "Active" if payment_confirmed else "Pending"
    now = utc_now()

    db["members"].update_one(
        {"_id": m_obj_id},
        {
            "$set": {
                "member_number": member_number,
                "is_approved": True,
                "registration_paid": payment_confirmed,
                "status": new_status,
                "approved_at": now,
            }
        },
    )
    # Propagate newly assigned member_number to member's registration payment
    db["payments"].update_many(
        {"member_id": m_obj_id},
        {"$set": {"member_number": member_number}},
    )

    updated = db["members"].find_one({"_id": m_obj_id})
    msg = (
        f"Member approved as {member_number} and activated!"
        if new_status == "Active"
        else f"Member approved and assigned {member_number}. Status stays Pending until registration payment is confirmed."
    )
    return jsonify({"message": msg, "member": serialize_doc(updated)})


@app.route("/api/admin/members/<member_id>/reject", methods=["POST"])
@admin_required
def admin_reject_member(member_id):
    """Reject a pending member registration."""
    db = get_db()
    m_obj_id = parse_object_id(member_id)
    if not m_obj_id:
        return jsonify({"error": "Invalid member ID."}), 400

    member = db["members"].find_one({"_id": m_obj_id, "role": "member"})
    if not member:
        return jsonify({"error": "Member not found."}), 404

    db["members"].update_one(
        {"_id": m_obj_id},
        {"$set": {"status": "Rejected", "is_approved": False}},
    )
    return jsonify({"message": "Member registration rejected."})


@app.route("/api/admin/payments", methods=["GET"])
@admin_required
def admin_list_payments():
    """List all M-Pesa and Bank Transfer payments for admin verification."""
    db = get_db()
    status_filter = request.args.get("status")
    query = {"status": status_filter} if status_filter in {"Pending", "Confirmed", "Rejected"} else {}
    docs = list(db["payments"].find(query).sort("created_at", DESCENDING))
    return jsonify({"payments": serialize_doc(docs)})


@app.route("/api/admin/payments/<payment_id>/confirm", methods=["POST"])
@admin_required
def admin_confirm_payment(payment_id):
    """
    Confirm a Pending payment.
    - If registration payment: marks registration_paid=True; activates member if approved.
    - If welfare or merry_go_round contribution: marks linked contribution Confirmed.
    """
    db = get_db()
    p_obj_id = parse_object_id(payment_id)
    if not p_obj_id:
        return jsonify({"error": "Invalid payment ID."}), 400

    payment = db["payments"].find_one({"_id": p_obj_id})
    if not payment:
        return jsonify({"error": "Payment record not found."}), 404

    if payment.get("status") == "Confirmed":
        return jsonify({"error": "Payment is already confirmed."}), 400

    data = request.get_json(silent=True) or {}
    remarks = str(data.get("admin_remarks", "")).strip()
    now = utc_now()

    db["payments"].update_one(
        {"_id": p_obj_id},
        {
            "$set": {
                "status": "Confirmed",
                "admin_remarks": remarks,
                "confirmed_at": now,
                "confirmed_by": g.current_user.get("full_name"),
            }
        },
    )

    if payment.get("type") == "registration":
        member = db["members"].find_one({"_id": payment["member_id"]})
        if member:
            update_member = {"registration_paid": True}
            if member.get("is_approved"):
                update_member["status"] = "Active"
                if not member.get("member_number"):
                    update_member["member_number"] = generate_next_member_number(db)
            db["members"].update_one({"_id": member["_id"]}, {"$set": update_member})
    else:
        db["contributions"].update_one(
            {"payment_id": p_obj_id},
            {"$set": {"status": "Confirmed", "confirmed_at": now}},
        )

    updated = db["payments"].find_one({"_id": p_obj_id})
    return jsonify({
        "message": "Payment confirmed successfully.",
        "payment": serialize_doc(updated),
    })


@app.route("/api/admin/payments/<payment_id>/reject", methods=["POST"])
@admin_required
def admin_reject_payment(payment_id):
    """Reject a Pending payment and update linked contribution or registration status."""
    db = get_db()
    p_obj_id = parse_object_id(payment_id)
    if not p_obj_id:
        return jsonify({"error": "Invalid payment ID."}), 400

    payment = db["payments"].find_one({"_id": p_obj_id})
    if not payment:
        return jsonify({"error": "Payment record not found."}), 404

    data = request.get_json(silent=True) or {}
    remarks = str(data.get("admin_remarks", "Payment verification failed.")).strip()

    db["payments"].update_one(
        {"_id": p_obj_id},
        {
            "$set": {
                "status": "Rejected",
                "admin_remarks": remarks,
                "confirmed_at": utc_now(),
                "confirmed_by": g.current_user.get("full_name"),
            }
        },
    )

    if payment.get("type") != "registration":
        db["contributions"].update_one(
            {"payment_id": p_obj_id},
            {"$set": {"status": "Rejected"}},
        )

    updated = db["payments"].find_one({"_id": p_obj_id})
    return jsonify({
        "message": "Payment rejected.",
        "payment": serialize_doc(updated),
    })


@app.route("/api/admin/welfare", methods=["GET"])
@admin_required
def admin_list_welfare():
    """List all welfare benefit claims for Admin review."""
    db = get_db()
    docs = list(db["welfare_requests"].find().sort("created_at", DESCENDING))
    return jsonify({"welfare_requests": serialize_doc(docs)})


@app.route("/api/admin/welfare/<request_id>/approve", methods=["POST"])
@admin_required
def admin_approve_welfare(request_id):
    """Approve a pending welfare claim and optionally record online disbursement ref."""
    db = get_db()
    r_obj_id = parse_object_id(request_id)
    if not r_obj_id:
        return jsonify({"error": "Invalid welfare request ID."}), 400

    claim = db["welfare_requests"].find_one({"_id": r_obj_id})
    if not claim:
        return jsonify({"error": "Welfare claim not found."}), 404

    data = request.get_json(silent=True) or {}
    payout_method = str(data.get("payout_method", "")).strip()
    payout_code = str(data.get("payout_transaction_code", "")).strip().upper()
    admin_notes = str(data.get("admin_notes", "")).strip()

    if payout_method and payout_method not in ALLOWED_PAYMENT_METHODS:
        return jsonify({"error": "Payout method must be M-Pesa or Bank Transfer (no cash)."}), 400

    db["welfare_requests"].update_one(
        {"_id": r_obj_id},
        {
            "$set": {
                "status": "Approved",
                "admin_notes": admin_notes,
                "payout_method": payout_method or None,
                "payout_transaction_code": payout_code or None,
                "reviewed_at": utc_now(),
                "reviewed_by": g.current_user.get("full_name"),
            }
        },
    )

    updated = db["welfare_requests"].find_one({"_id": r_obj_id})
    return jsonify({
        "message": f"Welfare claim approved for KES {claim.get('amount', 0):,}.",
        "welfare_request": serialize_doc(updated),
    })


@app.route("/api/admin/welfare/<request_id>/reject", methods=["POST"])
@admin_required
def admin_reject_welfare(request_id):
    """Reject a pending welfare claim with reason."""
    db = get_db()
    r_obj_id = parse_object_id(request_id)
    if not r_obj_id:
        return jsonify({"error": "Invalid welfare request ID."}), 400

    claim = db["welfare_requests"].find_one({"_id": r_obj_id})
    if not claim:
        return jsonify({"error": "Welfare claim not found."}), 404

    data = request.get_json(silent=True) or {}
    admin_notes = str(data.get("admin_notes", "Application did not meet verification requirements.")).strip()

    db["welfare_requests"].update_one(
        {"_id": r_obj_id},
        {
            "$set": {
                "status": "Rejected",
                "admin_notes": admin_notes,
                "reviewed_at": utc_now(),
                "reviewed_by": g.current_user.get("full_name"),
            }
        },
    )

    updated = db["welfare_requests"].find_one({"_id": r_obj_id})
    return jsonify({
        "message": "Welfare claim rejected.",
        "welfare_request": serialize_doc(updated),
    })


@app.route("/api/admin/merry-go-round/pay-next", methods=["POST"])
@admin_required
def admin_pay_next_mgr():
    """
    Pay the next person in the Merry-Go-Round FIFO queue (by join date).
    Admin supplies M-Pesa or Bank Transfer transaction reference.
    """
    db = get_db()
    state = compute_mgr_queue(db)
    next_recipient = state.get("next_recipient")

    if not next_recipient:
        return jsonify({"error": "No active members are currently enrolled in the Merry-Go-Round."}), 400

    data = request.get_json(silent=True) or {}
    method = str(data.get("method", "")).strip()
    tx_code = re.sub(r"\s+", "", str(data.get("transaction_code", "")).strip()).upper()
    notes = str(data.get("notes", "")).strip()

    if method not in ALLOWED_PAYMENT_METHODS:
        return jsonify({"error": "Only M-Pesa and Bank Transfer are allowed for payouts (no cash)."}), 400

    if len(tx_code) < 4:
        return jsonify({"error": "Please enter a valid M-Pesa or Bank Transfer payout transaction code."}), 400

    if db["merry_go_round"].find_one({"transaction_code": tx_code}):
        return jsonify({"error": f"Payout transaction code '{tx_code}' already exists."}), 409

    # Allow custom pot override if provided, otherwise default to expected FIFO pot (1000 * participants)
    amount = state["expected_pot"]
    if data.get("amount"):
        try:
            custom_amt = int(data["amount"])
            if custom_amt > 0:
                amount = custom_amt
        except (TypeError, ValueError):
            pass

    now = utc_now()
    payout_doc = {
        "cycle_number": state["cycle_number"],
        "member_id": ObjectId(next_recipient["_id"]),
        "member_number": next_recipient.get("member_number"),
        "member_name": next_recipient.get("full_name"),
        "joined_at": next_recipient.get("merry_go_round_joined_at") or next_recipient.get("created_at"),
        "participants_count": state["total_participants"],
        "amount": amount,
        "method": method,
        "transaction_code": tx_code,
        "notes": notes,
        "status": "Paid",
        "paid_at": now,
        "paid_by": g.current_user.get("full_name"),
    }
    res = db["merry_go_round"].insert_one(payout_doc)
    payout_doc["_id"] = res.inserted_id

    updated_state = compute_mgr_queue(db)
    return jsonify({
        "message": (
            f"Paid KES {amount:,} to {next_recipient.get('full_name')} "
            f"({next_recipient.get('member_number')}) via {method} ({tx_code})."
        ),
        "payout": serialize_doc(payout_doc),
        "merry_go_round": updated_state,
    }), 201


@app.route("/api/admin/meetings", methods=["POST"])
@admin_required
def admin_create_meeting():
    """
    Create a monthly online meeting.
    Automatically calculates the Last Sunday of the specified year and month.
    """
    db = get_db()
    data = request.get_json(silent=True) or {}

    now = utc_now()
    try:
        year = int(data.get("year", now.year))
        month = int(data.get("month", now.month))
        if not (1 <= month <= 12):
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "Valid year and month (1-12) are required."}), 400

    meeting_date = get_last_sunday(year, month)
    time_str = str(data.get("time", "")).strip()
    platform = str(data.get("platform", "Google Meet")).strip()
    meeting_link = str(data.get("meeting_link", "")).strip()
    agenda = str(data.get("agenda", "")).strip()
    month_name = calendar.month_name[month]
    title = str(data.get("title") or f"{month_name} {year} Staff Welfare & Chama Meeting").strip()

    if not time_str or not meeting_link or not agenda:
        return jsonify({"error": "Time, meeting link (Google Meet/Zoom), and agenda are required."}), 400

    meeting_doc = {
        "title": title,
        "year": year,
        "month": month,
        "date": meeting_date,  # Auto-calculated Last Sunday
        "time": time_str,
        "platform": platform,
        "meeting_link": meeting_link,
        "agenda": agenda,
        "attendance": [],
        "minutes_text": "",
        "minutes_file_url": None,
        "minutes_uploaded_at": None,
        "created_by": g.current_user.get("full_name"),
        "created_at": now,
    }
    res = db["meetings"].insert_one(meeting_doc)
    meeting_doc["_id"] = res.inserted_id

    return jsonify({
        "message": f"Meeting scheduled for Last Sunday ({meeting_date}) at {time_str}.",
        "meeting": serialize_doc(meeting_doc),
    }), 201


@app.route("/api/admin/meetings/<meeting_id>/minutes", methods=["POST"])
@admin_required
def admin_upload_minutes(meeting_id):
    """Upload meeting minutes (file and/or text summary) for a meeting."""
    db = get_db()
    m_obj_id = parse_object_id(meeting_id)
    if not m_obj_id:
        return jsonify({"error": "Invalid meeting ID."}), 400

    meeting = db["meetings"].find_one({"_id": m_obj_id})
    if not meeting:
        return jsonify({"error": "Meeting not found."}), 404

    minutes_file_url = meeting.get("minutes_file_url")
    if request.content_type and "multipart/form-data" in request.content_type:
        minutes_text = str(request.form.get("minutes_text", "")).strip()
        minutes_file = request.files.get("minutes_file")
        if minutes_file and minutes_file.filename:
            minutes_file_url, upload_err = save_uploaded_file(minutes_file, prefix="minutes")
            if upload_err:
                return jsonify({"error": upload_err}), 400
    else:
        data = request.get_json(silent=True) or {}
        minutes_text = str(data.get("minutes_text", "")).strip()

    if not minutes_text and not minutes_file_url:
        return jsonify({"error": "Please enter minutes text or upload a minutes document."}), 400

    db["meetings"].update_one(
        {"_id": m_obj_id},
        {
            "$set": {
                "minutes_text": minutes_text,
                "minutes_file_url": minutes_file_url,
                "minutes_uploaded_at": utc_now(),
                "minutes_uploaded_by": g.current_user.get("full_name"),
            }
        },
    )

    updated = db["meetings"].find_one({"_id": m_obj_id})
    return jsonify({
        "message": "Meeting minutes uploaded successfully.",
        "meeting": serialize_doc(updated),
    })


@app.route("/api/admin/settings", methods=["GET"])
@admin_required
def admin_get_settings():
    """Return current editable Welfare benefit amounts and fee settings."""
    db = get_db()
    return jsonify(get_chama_settings(db))


@app.route("/api/admin/settings", methods=["PUT", "POST"])
@admin_required
def admin_update_settings():
    """Update Welfare benefit amounts (Admin only)."""
    db = get_db()
    data = request.get_json(silent=True) or {}
    current = get_chama_settings(db)
    benefits = current["welfare_benefits"]

    incoming_benefits = data.get("welfare_benefits") or {}
    if not isinstance(incoming_benefits, dict):
        return jsonify({"error": "Invalid welfare_benefits payload."}), 400

    for benefit_type, rule in benefits.items():
        if benefit_type in incoming_benefits:
            raw_val = incoming_benefits[benefit_type]
            raw_amt = raw_val.get("amount") if isinstance(raw_val, dict) else raw_val
            try:
                amt = int(raw_amt)
                if amt <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return jsonify({"error": f"Invalid positive integer amount for '{benefit_type}'."}), 400
            rule["amount"] = amt

    doc = {
        "_id": "chama_settings",
        "registration_fee": current["registration_fee"],
        "welfare_monthly_fee": current["welfare_monthly_fee"],
        "merry_go_round_monthly_fee": current["merry_go_round_monthly_fee"],
        "welfare_benefits": benefits,
        "updated_at": utc_now(),
        "updated_by": g.current_user.get("full_name"),
    }
    db["settings"].update_one({"_id": "chama_settings"}, {"$set": doc}, upsert=True)

    return jsonify({
        "message": "Welfare benefit settings updated successfully.",
        **get_chama_settings(db),
    })


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    print(f"Starting Kisii University Staff Welfare & Merry-Go-Round Chama on http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=True)
