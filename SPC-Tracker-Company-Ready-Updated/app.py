"""
SPC Tracker v3.0
Run: python app.py  →  http://127.0.0.1:5001
Default admin: admin@spctracker.local / Admin@123
"""
import os, io, csv, math, json, uuid, random
from datetime import datetime, date, timedelta
from functools import wraps

import numpy as np
import pandas as pd
from flask import (Flask, render_template, request, redirect,
                   url_for, flash, send_file, session)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

MEASUREMENTS_FILE = os.path.join(DATA_DIR, "measurements.csv")
MACHINES_FILE     = os.path.join(DATA_DIR, "machines.json")
PRODUCTS_FILE     = os.path.join(DATA_DIR, "products.json")
DEFECTS_FILE      = os.path.join(DATA_DIR, "defects.csv")
ACTIONS_FILE      = os.path.join(DATA_DIR, "actions.json")
USERS_FILE        = os.path.join(DATA_DIR, "users.json")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "spc-tracker-v3-secret-2024")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

MEASUREMENT_COLS = ["id","timestamp","machine_code","part_number","vmc_setup",
                    "operation","batch_number","sample_number","value","unit","operator","remarks"]
DEFECT_COLS = ["id","timestamp","machine_code","part_number","defect_type","severity","part_ref","description"]
MIN_POINTS = 5

# ── helpers ───────────────────────────────────────────────────────────────────
def _read_csv(path, cols):
    if os.path.exists(path):
        try:
            df = pd.read_csv(path, dtype=str)
            for c in cols:
                if c not in df.columns: df[c] = ""
            return df[cols]
        except Exception: pass
    return pd.DataFrame(columns=cols)

def _write_csv(df, path): df.to_csv(path, index=False)

def _read_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f: return json.load(f)
        except Exception: pass
    return default

def _write_json(data, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)

def _next_id(df):
    if df.empty or "id" not in df.columns or df["id"].dropna().empty: return "1"
    try: return str(int(df["id"].dropna().astype(int).max()) + 1)
    except: return str(uuid.uuid4().hex[:8])

# ── user helpers ──────────────────────────────────────────────────────────────
def get_users(): return _read_json(USERS_FILE, [])
def save_users(u): _write_json(u, USERS_FILE)
def get_user_by_id(uid): return next((u for u in get_users() if str(u["id"]) == str(uid)), None)
def get_user_by_email(email): return next((u for u in get_users() if u["email"] == email.lower()), None)

# ── machine helpers ───────────────────────────────────────────────────────────
def get_machines(): return _read_json(MACHINES_FILE, [])
def save_machines(m): _write_json(m, MACHINES_FILE)
def get_machine(code): return next((m for m in get_machines() if m["code"] == code), None)
def machine_codes(): return [m["code"] for m in get_machines()]

# ── product helpers ───────────────────────────────────────────────────────────
def get_products(): return _read_json(PRODUCTS_FILE, [])
def save_products(p): _write_json(p, PRODUCTS_FILE)
def get_product(pn): return next((p for p in get_products() if p["part_number"] == pn), None)
def product_part_numbers(): return [p["part_number"] for p in get_products()]

# ── measurement helpers ───────────────────────────────────────────────────────
def get_measurements(): return _read_csv(MEASUREMENTS_FILE, MEASUREMENT_COLS)
def save_measurements(df): _write_csv(df, MEASUREMENTS_FILE)

def add_measurement(row):
    df = get_measurements()
    row["id"] = _next_id(df)
    if not row.get("timestamp"): row["timestamp"] = datetime.now().isoformat(timespec="seconds")
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    save_measurements(df)
    return row["id"]

# ── defect helpers ────────────────────────────────────────────────────────────
def get_defects(): return _read_csv(DEFECTS_FILE, DEFECT_COLS)
def save_defects(df): _write_csv(df, DEFECTS_FILE)

def add_defect(row):
    df = get_defects()
    row["id"] = _next_id(df)
    if not row.get("timestamp"): row["timestamp"] = datetime.now().isoformat(timespec="seconds")
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    save_defects(df)
    return row["id"]

# ── action helpers ────────────────────────────────────────────────────────────
def get_actions(): return _read_json(ACTIONS_FILE, [])
def save_actions(a): _write_json(a, ACTIONS_FILE)

# ── SPC ───────────────────────────────────────────────────────────────────────
def calc_spc(values, lsl=None, usl=None):
    vals = np.asarray([v for v in values if v is not None and math.isfinite(float(v))], dtype=float)
    n = len(vals)
    if n == 0: return {}
    mean = float(np.mean(vals))
    std  = float(np.std(vals, ddof=1)) if n > 1 else 0.0
    vmin, vmax = float(np.min(vals)), float(np.max(vals))
    median = float(np.median(vals))
    mr = np.abs(np.diff(vals)) if n > 1 else np.array([0.0])
    mr_bar = float(np.mean(mr))
    sigma = mr_bar / 1.128 if mr_bar > 0 else std
    insufficient = n < MIN_POINTS
    ucl, lcl = mean + 3 * sigma, mean - 3 * sigma
    ucl_mr = 3.267 * mr_bar
    spec_known = (lsl is not None and usl is not None
                  and math.isfinite(float(lsl)) and math.isfinite(float(usl)))
    cp = cpk = None; out_spec = []; in_spec_pct = None
    if spec_known and std > 0:
        cp  = round((usl - lsl) / (6 * std), 4)
        cpk = round(min((usl - mean) / (3 * std), (mean - lsl) / (3 * std)), 4)
    if spec_known:
        out_spec = [int(i+1) for i, v in enumerate(vals) if v > usl or v < lsl]
        in_spec_pct = round(100 * (1 - len(out_spec) / n), 2)
    out_control = [] if insufficient else [int(i+1) for i, v in enumerate(vals) if v > ucl or v < lcl]
    we2 = []
    if not insufficient and n >= 3:
        for i in range(n - 2):
            if sum(1 for v in vals[i:i+3] if abs(v - mean) > 2 * sigma) >= 2:
                we2.extend([i+1, i+2, i+3])
        we2 = sorted(set(we2))
    return dict(n=n, mean=round(mean, 6), std=round(std, 6), median=round(median, 6),
                vmin=round(vmin, 6), vmax=round(vmax, 6), vrange=round(vmax - vmin, 6),
                mr_bar=round(mr_bar, 6), sigma=round(sigma, 6),
                ucl=round(ucl, 6), lcl=round(lcl, 6), ucl_mr=round(ucl_mr, 6),
                cp=cp, cpk=cpk, spec_known=spec_known, lsl=lsl, usl=usl,
                out_control=out_control, out_spec=out_spec, in_spec_pct=in_spec_pct,
                we2_violations=we2 if not insufficient else [], insufficient=insufficient,
                mr_values=[round(float(v), 6) for v in mr])

def get_analysis(machine_code=None, part_number=None, vmc_setup=None, operation=None):
    df = get_measurements()
    if df.empty: return None, df
    if machine_code: df = df[df["machine_code"] == machine_code]
    if part_number:  df = df[df["part_number"] == part_number]
    if vmc_setup:    df = df[df["vmc_setup"] == vmc_setup]
    if operation:    df = df[df["operation"] == operation]
    df = df.copy()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.sort_values("timestamp")
    if df.empty: return None, df
    pn = part_number or (df["part_number"].iloc[0] if "part_number" in df.columns else None)
    product = get_product(pn) if pn else None
    lsl = float(product["lsl"]) if product and product.get("lsl") not in (None, "", "TBD") else None
    usl = float(product["usl"]) if product and product.get("usl") not in (None, "", "TBD") else None
    return calc_spc(df["value"].tolist(), lsl, usl), df

# ── auth decorators ───────────────────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.url))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        user = get_user_by_id(session["user_id"])
        if not user or user.get("role") != "admin":
            flash("Admin access required.", "danger")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return decorated

# ── seed data ─────────────────────────────────────────────────────────────────
def seed_initial_data():
    # Users
    if not get_users():
        save_users([{
            "id": "1", "name": "Admin",
            "email": "admin@spctracker.local",
            "password_hash": generate_password_hash("Admin@123"),
            "role": "admin", "active": True,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "reset_token": None, "reset_token_expiry": None
        }])

    # Machine
    if not get_machines():
        save_machines([{"code": "VMC-01", "name": "Vertical Machining Center 1",
                        "department": "Production", "status": "Running",
                        "notes": "Outer Cover 4111 — all 3 setups"}])

    # Product
    if not get_products():
        save_products([{"part_number": "4111", "name": "Outer Cover",
                        "characteristic": "Finish Bore Diameter", "unit": "mm",
                        "target": "18.90", "lsl": "TBD", "usl": "TBD",
                        "notes": "PENDING: obtain approved LSL/USL from engineering drawing"}])

    # Mock measurements — all 3 VMC setups from handwritten sheet
    if get_measurements().empty:
        random.seed(42)
        rows = []; row_id = 1; base = datetime.now() - timedelta(days=7)

        def mock(setup, op, center, std_dev, unit="mm", n=25):
            nonlocal row_id
            result = []
            for i in range(n):
                ts = (base + timedelta(minutes=row_id * 17)).isoformat(timespec="seconds")
                v  = round(center + random.gauss(0, std_dev), 4)
                result.append({
                    "id": str(row_id), "timestamp": ts,
                    "machine_code": "VMC-01", "part_number": "4111",
                    "vmc_setup": setup, "operation": op,
                    "batch_number": "MOCK-BATCH-001",
                    "sample_number": str(i + 1), "value": str(v),
                    "unit": unit, "operator": "Mock Inspector",
                    "remarks": "MOCK DATA — replace with real readings"
                })
                row_id += 1
            return result

        # VMC 1st setup
        rows += mock("VMC Setup 1", "Face Milling Dim1 (21.5mm)", 21.5,  0.018)
        rows += mock("VMC Setup 1", "Face Milling Dim2 (15.5mm)", 15.5,  0.014)
        rows += mock("VMC Setup 1", "Drilling 8.00mm",             8.00,  0.008)
        rows += mock("VMC Setup 1", "Drilling 8.60mm",             8.60,  0.009)
        rows += mock("VMC Setup 1", "U-Drill 18.5mm",             18.5,  0.012)
        rows += mock("VMC Setup 1", "Finish Bore 18.90mm",        18.90,  0.015)
        rows += mock("VMC Setup 1", "Chamfer 30deg",              30.0,   0.10, "deg")
        # VMC 2nd setup
        rows += mock("VMC Setup 2", "Face Milling Dim1 (21.0mm)", 21.0,  0.016)
        rows += mock("VMC Setup 2", "Face Milling Dim2 (15.0mm)", 15.0,  0.013)
        rows += mock("VMC Setup 2", "Chamfer 30deg",              30.0,   0.10, "deg")
        # VMC 3rd setup
        rows += mock("VMC Setup 3", "Face Milling 20mm Cutter",   20.0,  0.017)
        rows += mock("VMC Setup 3", "Drill 10.8mm",               10.8,  0.010)
        rows += mock("VMC Setup 3", "Chamfer 45deg",              45.0,   0.12, "deg")
        save_measurements(pd.DataFrame(rows, columns=MEASUREMENT_COLS))

    # Defect
    if get_defects().empty:
        add_defect({"machine_code": "VMC-01", "part_number": "4111",
                    "defect_type": "Dimensional Error", "severity": "Medium",
                    "part_ref": "MOCK-001", "description": "MOCK RECORD"})

    # Action
    if not get_actions():
        save_actions([{"id": "1", "defect_id": "",
                       "problem": "Finish bore oversize (mock)",
                       "root_cause": "Tool wear",
                       "action": "Replace boring insert",
                       "owner": "Maintenance",
                       "due_date": (date.today() + timedelta(days=7)).isoformat(),
                       "status": "Open", "remarks": "MOCK RECORD"}])

# ── context ───────────────────────────────────────────────────────────────────
@app.context_processor
def inject_globals():
    current_user = get_user_by_id(session["user_id"]) if session.get("user_id") else None
    return {"today": date.today(), "app_version": "3.0", "current_user": current_user}

# ── auth routes ───────────────────────────────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"): return redirect(url_for("dashboard"))
    if request.method == "POST":
        email    = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user     = get_user_by_email(email)
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "danger")
        elif not user.get("active", True):
            flash("Your account is inactive. Contact an administrator.", "danger")
        else:
            session.clear()
            session["user_id"] = str(user["id"])
            flash(f"Welcome, {user['name']}!", "success")
            return redirect(request.args.get("next") or url_for("dashboard"))
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    token_display = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user  = get_user_by_email(email)
        if user:
            token  = str(random.randint(100000, 999999))
            expiry = (datetime.now() + timedelta(minutes=30)).isoformat(timespec="seconds")
            users  = get_users()
            for u in users:
                if str(u["id"]) == str(user["id"]):
                    u["reset_token"] = token
                    u["reset_token_expiry"] = expiry
                    break
            save_users(users)
            token_display = token
        else:
            flash("If that email is registered, a reset token was generated.", "info")
    return render_template("forgot_password.html", token_display=token_display)

@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if request.method == "POST":
        email     = request.form.get("email", "").strip().lower()
        token     = request.form.get("token", "").strip()
        new_pass  = request.form.get("new_password", "")
        confirm   = request.form.get("confirm_password", "")
        user = get_user_by_email(email)
        if not user:
            flash("Invalid email.", "danger")
            return redirect(url_for("reset_password"))
        if user.get("reset_token") != token:
            flash("Invalid or expired token.", "danger")
            return redirect(url_for("reset_password"))
        try:
            if datetime.now() > datetime.fromisoformat(user["reset_token_expiry"]):
                flash("Token expired. Request a new one.", "danger")
                return redirect(url_for("forgot_password"))
        except Exception:
            flash("Invalid token. Request a new one.", "danger")
            return redirect(url_for("forgot_password"))
        if len(new_pass) < 6:
            flash("Password must be at least 6 characters.", "danger")
            return redirect(url_for("reset_password"))
        if new_pass != confirm:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("reset_password"))
        users = get_users()
        for u in users:
            if str(u["id"]) == str(user["id"]):
                u["password_hash"]     = generate_password_hash(new_pass)
                u["reset_token"]       = None
                u["reset_token_expiry"] = None
                break
        save_users(users)
        flash("Password updated successfully. Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("reset_password.html")

# ── admin ─────────────────────────────────────────────────────────────────────
@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        action = request.form.get("_action", "")

        if action == "create_user":
            name     = request.form.get("name", "").strip()
            email    = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "").strip()
            role     = request.form.get("role", "quality_engineer")
            if not name or not email or not password:
                flash("Name, email and password are required.", "danger")
            elif get_user_by_email(email):
                flash("That email is already registered.", "danger")
            elif len(password) < 6:
                flash("Password must be at least 6 characters.", "danger")
            else:
                users = get_users()
                nid   = str(max([int(u["id"]) for u in users
                                 if str(u.get("id","0")).isdigit()], default=0) + 1)
                users.append({"id": nid, "name": name, "email": email,
                               "password_hash": generate_password_hash(password),
                               "role": role, "active": True,
                               "created_at": datetime.now().isoformat(timespec="seconds"),
                               "reset_token": None, "reset_token_expiry": None})
                save_users(users)
                flash(f"User '{name}' created successfully.", "success")

        elif action == "toggle_active":
            uid = request.form.get("user_id", "").strip()
            if uid == str(session.get("user_id")):
                flash("You cannot deactivate your own account.", "danger")
            else:
                users = get_users()
                for u in users:
                    if str(u["id"]) == uid:
                        u["active"] = not u.get("active", True)
                        flash(f"User '{u['name']}' {'activated' if u['active'] else 'deactivated'}.", "success")
                        break
                save_users(users)

        elif action == "delete_user":
            uid = request.form.get("user_id", "").strip()
            if uid == str(session.get("user_id")):
                flash("You cannot delete your own account.", "danger")
            else:
                users  = get_users()
                target = next((u for u in users if str(u["id"]) == uid), None)
                if target:
                    save_users([u for u in users if str(u["id"]) != uid])
                    flash(f"User '{target['name']}' deleted.", "success")

        return redirect(url_for("admin"))
    return render_template("admin.html", users=get_users())

# ── dashboard ─────────────────────────────────────────────────────────────────
@app.route("/")
@login_required
def dashboard():
    machines = get_machines(); products = get_products()
    df_all = get_measurements(); df_def = get_defects()
    total = len(df_all); defect_count = len(df_def)
    defect_rate = round(defect_count / (total + defect_count) * 100, 2) if (total + defect_count) else 0
    analyses = []; in_control = 0
    for m in machines:
        a, mdf = get_analysis(machine_code=m["code"])
        if a:
            ok = len(a["out_control"]) == 0 and not a.get("insufficient", True)
            if ok: in_control += 1
            analyses.append({"machine": m, "analysis": a,
                              "count": len(mdf), "values": mdf["value"].tolist(), "ok": ok})
    cpks = [x["analysis"]["cpk"] for x in analyses if x["analysis"].get("cpk") is not None]
    avg_cpk = round(sum(cpks) / len(cpks), 2) if cpks else None
    selected = analyses[0] if analyses else None
    recent_rows = []
    if not df_all.empty:
        df_r = df_all.copy()
        df_r["timestamp"] = pd.to_datetime(df_r["timestamp"], errors="coerce")
        df_r = df_r.sort_values("timestamp", ascending=False).head(8)
        for _, row in df_r.iterrows():
            product = get_product(row["part_number"])
            try: val = float(row["value"])
            except: val = None
            lsl = usl = None
            if product:
                try: lsl = float(product["lsl"]); usl = float(product["usl"])
                except: pass
            spec_status = "—"
            if val is not None and lsl is not None and usl is not None:
                spec_status = "Within Spec" if lsl <= val <= usl else "Out of Spec"
            recent_rows.append({
                "timestamp": row["timestamp"].strftime("%d %b %H:%M") if pd.notna(row["timestamp"]) else "—",
                "machine_code": row["machine_code"], "part_number": row["part_number"],
                "operation": row.get("operation", ""),
                "value": f"{val:.4f}" if val is not None else "—",
                "unit": row.get("unit", "mm"), "spec_status": spec_status})
    defect_counts = []
    if not df_def.empty:
        vc = df_def["defect_type"].value_counts()
        defect_counts = list(zip(vc.index.tolist(), vc.values.tolist()))
    alerts = []
    for item in analyses:
        a = item["analysis"]; mc = item["machine"]["code"]
        if a.get("insufficient"):
            alerts.append(("warning", f"{mc}: fewer than {MIN_POINTS} measurements"))
        elif a.get("out_control"):
            alerts.append(("danger", f"{mc}: {len(a['out_control'])} point(s) outside control limits"))
        if a.get("out_spec"):
            alerts.append(("danger", f"{mc}: {len(a['out_spec'])} measurement(s) outside specification"))
        if not a.get("spec_known"):
            alerts.append(("warning", f"{mc}: specification limits not yet confirmed"))
    if not machines: alerts.append(("warning", "No machines configured."))
    return render_template("dashboard.html",
        machines=machines, products=products, total=total,
        defect_count=defect_count, defect_rate=defect_rate,
        in_control=in_control, avg_cpk=avg_cpk,
        analyses=analyses, selected=selected,
        selected_values=selected["values"] if selected else [],
        recent_rows=recent_rows, defect_counts=defect_counts,
        alerts=alerts, MIN_POINTS=MIN_POINTS)

# ── machines ──────────────────────────────────────────────────────────────────
@app.route("/machines", methods=["GET", "POST"])
@login_required
def machines():
    if request.method == "POST":
        action = request.form.get("_action", "add")
        if action == "add":
            code = request.form.get("code", "").strip().upper()
            name = request.form.get("name", "").strip()
            if not code or not name: flash("Code and name required.", "danger")
            elif code in machine_codes(): flash(f"'{code}' already exists.", "danger")
            else:
                m_list = get_machines()
                m_list.append({"code": code, "name": name,
                               "department": request.form.get("department", "Production"),
                               "status": request.form.get("status", "Running"),
                               "notes": request.form.get("notes", "").strip()})
                save_machines(m_list); flash(f"Machine {code} added.", "success")
        elif action == "edit":
            code = request.form.get("code", "").strip().upper()
            m_list = get_machines()
            for m in m_list:
                if m["code"] == code:
                    m["name"]       = request.form.get("name", m["name"]).strip()
                    m["department"] = request.form.get("department", m["department"]).strip()
                    m["status"]     = request.form.get("status", m["status"])
                    m["notes"]      = request.form.get("notes", m.get("notes", "")).strip()
                    break
            save_machines(m_list); flash(f"Machine {code} updated.", "success")
        elif action == "deactivate":
            code = request.form.get("code", "").strip().upper()
            m_list = get_machines(); df = get_measurements()
            has_data = not df.empty and (df["machine_code"] == code).any()
            for m in m_list:
                if m["code"] == code: m["status"] = "Deactivated"; break
            save_machines(m_list)
            flash(f"Machine {code} deactivated. {'Measurements preserved.' if has_data else ''}",
                  "warning" if has_data else "success")
        elif action == "delete":
            code = request.form.get("code", "").strip().upper()
            df = get_measurements()
            if not df.empty and (df["machine_code"] == code).any():
                flash(f"Cannot delete {code}: has measurement history. Deactivate instead.", "danger")
            else:
                save_machines([m for m in get_machines() if m["code"] != code])
                flash(f"{code} deleted.", "success")
        return redirect(url_for("machines"))
    mdf = get_measurements()
    mach_counts = mdf["machine_code"].value_counts().to_dict() if not mdf.empty else {}
    return render_template("machines.html", machines=get_machines(), mach_counts=mach_counts)

# ── products ──────────────────────────────────────────────────────────────────
@app.route("/products", methods=["GET", "POST"])
@login_required
def products():
    if request.method == "POST":
        action = request.form.get("_action", "add")
        if action == "add":
            pn   = request.form.get("part_number", "").strip()
            name = request.form.get("name", "").strip()
            if not pn or not name: flash("Part number and name required.", "danger")
            elif pn in product_part_numbers(): flash(f"'{pn}' already exists.", "danger")
            else:
                lsl = request.form.get("lsl", "TBD").strip() or "TBD"
                usl = request.form.get("usl", "TBD").strip() or "TBD"
                for label, val in [("LSL", lsl), ("USL", usl)]:
                    if val != "TBD":
                        try: float(val)
                        except: flash(f"{label} must be a number or TBD.", "danger"); return redirect(url_for("products"))
                if lsl != "TBD" and usl != "TBD" and float(lsl) >= float(usl):
                    flash("LSL must be less than USL.", "danger"); return redirect(url_for("products"))
                p_list = get_products()
                p_list.append({"part_number": pn, "name": name,
                               "characteristic": request.form.get("characteristic", ""),
                               "unit": request.form.get("unit", "mm"),
                               "target": request.form.get("target", ""),
                               "lsl": lsl, "usl": usl,
                               "notes": request.form.get("notes", "")})
                save_products(p_list); flash(f"Product {pn} added.", "success")
        elif action == "edit":
            pn = request.form.get("part_number", "").strip()
            p_list = get_products()
            for p in p_list:
                if p["part_number"] == pn:
                    p["name"]           = request.form.get("name", p["name"]).strip()
                    p["characteristic"] = request.form.get("characteristic", p["characteristic"]).strip()
                    p["unit"]           = request.form.get("unit", p["unit"]).strip()
                    p["target"]         = request.form.get("target", p.get("target", "")).strip()
                    new_lsl = request.form.get("lsl", p["lsl"]).strip() or "TBD"
                    new_usl = request.form.get("usl", p["usl"]).strip() or "TBD"
                    for label, val in [("LSL", new_lsl), ("USL", new_usl)]:
                        if val != "TBD":
                            try: float(val)
                            except: flash(f"{label} must be a number or TBD.", "danger"); return redirect(url_for("products"))
                    p["lsl"] = new_lsl; p["usl"] = new_usl
                    p["notes"] = request.form.get("notes", p.get("notes", "")).strip()
                    break
            save_products(p_list); flash(f"Product {pn} updated.", "success")
        elif action == "delete":
            pn = request.form.get("part_number", "").strip()
            df = get_measurements()
            if not df.empty and (df["part_number"] == pn).any():
                flash(f"Cannot delete {pn}: measurements linked.", "danger")
            else:
                save_products([p for p in get_products() if p["part_number"] != pn])
                flash(f"Product {pn} deleted.", "success")
        return redirect(url_for("products"))
    return render_template("products.html", products=get_products())

# ── measurements ──────────────────────────────────────────────────────────────
@app.route("/measurements", methods=["GET", "POST"])
@login_required
def measurements():
    if request.method == "POST":
        errors = []
        mc      = request.form.get("machine_code", "").strip()
        pn      = request.form.get("part_number", "").strip()
        val_str = request.form.get("value", "").strip()
        if not mc: errors.append("Machine required.")
        elif mc not in machine_codes(): errors.append(f"Machine '{mc}' not found.")
        if not pn: errors.append("Product required.")
        elif pn not in product_part_numbers(): errors.append(f"Part '{pn}' not found.")
        try:
            value = float(val_str)
            if not math.isfinite(value): raise ValueError()
        except: errors.append("Value must be a valid number."); value = None
        try: sample = int(request.form.get("sample_number", "1") or "1")
        except: errors.append("Sample number must be integer."); sample = 1
        ts_raw = request.form.get("timestamp", "").strip(); ts = None
        if ts_raw:
            try: ts = datetime.fromisoformat(ts_raw).isoformat(timespec="seconds")
            except: errors.append("Invalid date/time.")
        if errors:
            for e in errors: flash(e, "danger")
        else:
            add_measurement({"machine_code": mc, "part_number": pn,
                "vmc_setup":    request.form.get("vmc_setup", "").strip(),
                "operation":    request.form.get("operation", "").strip(),
                "batch_number": request.form.get("batch_number", "").strip(),
                "sample_number": str(sample), "value": str(value),
                "unit":     request.form.get("unit", "mm").strip() or "mm",
                "operator": request.form.get("operator", "").strip() or "Operator",
                "remarks":  request.form.get("remarks", "").strip(),
                "timestamp": ts or ""})
            flash("Measurement recorded.", "success")
        return redirect(url_for("measurements"))

    mc_f  = request.args.get("machine_code", "").strip()
    pn_f  = request.args.get("part_number", "").strip()
    b_f   = request.args.get("batch", "").strip()
    s_f   = request.args.get("vmc_setup", "").strip()
    o_f   = request.args.get("operation", "").strip()
    df_from = request.args.get("date_from", "")
    df_to   = request.args.get("date_to", "")
    df = get_measurements()
    if not df.empty:
        if mc_f:  df = df[df["machine_code"] == mc_f]
        if pn_f:  df = df[df["part_number"] == pn_f]
        if b_f:   df = df[df["batch_number"].str.contains(b_f, case=False, na=False)]
        if s_f:   df = df[df["vmc_setup"] == s_f]
        if o_f:   df = df[df["operation"].str.contains(o_f, case=False, na=False)]
        if df_from or df_to:
            df["_ts"] = pd.to_datetime(df["timestamp"], errors="coerce")
            if df_from:
                try: df = df[df["_ts"] >= pd.to_datetime(df_from)]
                except: flash("Invalid from-date.", "warning")
            if df_to:
                try: df = df[df["_ts"] <= pd.to_datetime(df_to) + timedelta(days=1)]
                except: flash("Invalid to-date.", "warning")
            df = df.drop(columns=["_ts"])
        df["_ts2"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.sort_values("_ts2", ascending=False).drop(columns=["_ts2"])
    rows = df.head(300).to_dict(orient="records") if not df.empty else []
    for row in rows:
        product = get_product(row.get("part_number", ""))
        try: val = float(row["value"])
        except: val = None
        lsl = usl = None
        if product:
            try: lsl = float(product["lsl"]); usl = float(product["usl"])
            except: pass
        if val is not None and lsl is not None and usl is not None:
            row["spec_status"] = "Within Spec" if lsl <= val <= usl else "Out of Spec"
            row["spec_class"]  = "good" if lsl <= val <= usl else "bad"
        else: row["spec_status"] = "No Spec"; row["spec_class"] = "warn"
    all_df = get_measurements()
    unique_setups = sorted(all_df["vmc_setup"].dropna().unique().tolist()) if not all_df.empty else []
    unique_ops    = sorted(all_df["operation"].dropna().unique().tolist())  if not all_df.empty else []
    return render_template("measurements.html",
        rows=rows, total_unfiltered=len(get_measurements()),
        machines=get_machines(), products=get_products(),
        unique_setups=unique_setups, unique_ops=unique_ops,
        mc_filter=mc_f, pn_filter=pn_f, batch_filter=b_f,
        setup_filter=s_f, op_filter=o_f, date_from=df_from, date_to=df_to,
        import_error_key=request.args.get("import_error_key", ""))

@app.post("/measurements/<row_id>/delete")
@login_required
def delete_measurement(row_id):
    df = get_measurements(); df = df[df["id"] != str(row_id)]
    save_measurements(df); flash("Measurement deleted.", "success")
    return redirect(url_for("measurements"))

def _clean_col(name): return str(name).strip().lower().replace(" ", "_").replace("-", "_")

@app.post("/measurements/import")
@login_required
def import_csv():
    f = request.files.get("file")
    if not f or not f.filename: flash("Choose a file.", "danger"); return redirect(url_for("measurements"))
    filename = (f.filename or "").lower()
    try:
        if filename.endswith(".csv"):   df_in = pd.read_csv(f, dtype=str)
        elif filename.endswith(".xlsx"): df_in = pd.read_excel(f, dtype=str)
        else: flash("Only .csv or .xlsx supported.", "danger"); return redirect(url_for("measurements"))
    except Exception as e: flash(f"Cannot read file: {e}", "danger"); return redirect(url_for("measurements"))
    if df_in.empty: flash("File has no data rows.", "warning"); return redirect(url_for("measurements"))
    df_in.columns = [_clean_col(c) for c in df_in.columns]
    aliases = {
        "machine_code":  ["machine_code","machine","machine_no"],
        "part_number":   ["part_number","part_no","product"],
        "vmc_setup":     ["vmc_setup","setup","vmc"],
        "operation":     ["operation","op","process"],
        "batch_number":  ["batch_number","batch","lot"],
        "sample_number": ["sample_number","sample"],
        "value":         ["value","measurement","reading","measured_value"],
        "unit":          ["unit","units"],
        "operator":      ["operator","inspector"],
        "timestamp":     ["timestamp","date","datetime"],
        "remarks":       ["remarks","notes","comment"]
    }
    rename = {}
    for target, names in aliases.items():
        for n in names:
            if n in df_in.columns and target not in rename.values():
                rename[n] = target; break
    df_in = df_in.rename(columns=rename)
    missing = [c for c in ["machine_code","part_number","value"] if c not in df_in.columns]
    if missing: flash(f"Missing columns: {', '.join(missing)}", "danger"); return redirect(url_for("measurements"))
    valid = []; errors = []
    known_mc = set(machine_codes()); known_pn = set(product_part_numbers())
    for idx, row in df_in.iterrows():
        errs = []
        mc = str(row.get("machine_code", "")).strip()
        pn = str(row.get("part_number", "")).strip()
        if not mc or mc.lower() in ("nan",""): errs.append("machine_code empty")
        elif mc not in known_mc: errs.append(f"machine_code '{mc}' not found")
        if not pn or pn.lower() in ("nan",""): errs.append("part_number empty")
        elif pn not in known_pn: errs.append(f"part_number '{pn}' not found")
        val_s = str(row.get("value", "")).strip()
        try:
            val = float(val_s)
            if not math.isfinite(val): raise ValueError()
        except: errs.append(f"value '{val_s}' not a number"); val = None
        ts_r = str(row.get("timestamp", "")).strip(); ts = None
        if ts_r and ts_r.lower() not in ("nan","","nat"):
            p2 = pd.to_datetime(ts_r, errors="coerce")
            if pd.isna(p2): errs.append(f"timestamp '{ts_r}' invalid")
            else: ts = p2.isoformat(timespec="seconds")
        if errs:
            errors.append({"row": idx+2, "machine_code": mc, "part_number": pn,
                           "value": val_s, "reason": "; ".join(errs),
                           "suggestion": "Correct values and re-import."})
        else:
            def _s(k, fb=""):
                v = str(row.get(k, fb)).strip()
                return "" if v.lower() in ("nan","") else v
            valid.append({"machine_code": mc, "part_number": pn,
                "vmc_setup":    _s("vmc_setup"),  "operation":    _s("operation"),
                "batch_number": _s("batch_number"), "sample_number": _s("sample_number"),
                "value": str(val), "unit": _s("unit","mm") or "mm",
                "operator": _s("operator","Imported") or "Imported",
                "remarks": _s("remarks"), "timestamp": ts or ""})
    if valid:
        df_ex = get_measurements(); start = int(_next_id(df_ex))
        new_df = pd.DataFrame(valid)
        new_df["id"] = [str(start + i) for i in range(len(new_df))]
        save_measurements(pd.concat([df_ex, new_df[MEASUREMENT_COLS]], ignore_index=True))
    error_key = ""
    if errors:
        error_key = f"import_err_{uuid.uuid4().hex[:12]}"
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["row","machine_code","part_number","value","reason","suggestion"])
        w.writeheader(); w.writerows(errors)
        session[error_key] = buf.getvalue()
    if valid and errors:   flash(f"Imported {len(valid)} rows. {len(errors)} skipped — download error report.", "warning")
    elif valid:            flash(f"Imported {len(valid)} rows successfully.", "success")
    else:                  flash(f"No rows imported. {len(errors)} errors — download error report.", "danger")
    return redirect(url_for("measurements", import_error_key=error_key))

@app.get("/measurements/import-errors/<key>")
@login_required
def import_errors(key):
    content = session.get(key)
    if not content: flash("Error report expired.", "warning"); return redirect(url_for("measurements"))
    return send_file(io.BytesIO(content.encode()), as_attachment=True,
                     download_name="spc_import_errors.csv", mimetype="text/csv")

@app.get("/measurements/export")
@login_required
def export_measurements():
    mc_f = request.args.get("machine_code",""); pn_f = request.args.get("part_number","")
    b_f  = request.args.get("batch",""); df_from = request.args.get("date_from",""); df_to = request.args.get("date_to","")
    fmt  = request.args.get("format","csv").lower()
    df   = get_measurements()
    if not df.empty:
        if mc_f: df = df[df["machine_code"] == mc_f]
        if pn_f: df = df[df["part_number"] == pn_f]
        if b_f:  df = df[df["batch_number"].str.contains(b_f, case=False, na=False)]
        if df_from or df_to:
            df["_ts"] = pd.to_datetime(df["timestamp"], errors="coerce")
            if df_from:
                try: df = df[df["_ts"] >= pd.to_datetime(df_from)]
                except: pass
            if df_to:
                try: df = df[df["_ts"] <= pd.to_datetime(df_to) + timedelta(days=1)]
                except: pass
            df = df.drop(columns=["_ts"])
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
        wb = Workbook(); ws = wb.active; ws.title = "Measurements"
        ws.append(MEASUREMENT_COLS)
        for cell in ws[1]: cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="17365D")
        for _, row in df.iterrows(): ws.append([str(row.get(c, "")) for c in MEASUREMENT_COLS])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(max(len(str(c.value or "")) for c in col)+3, 32)
        ws.auto_filter.ref = ws.dimensions; ws.freeze_panes = "A2"
        buf = io.BytesIO(); wb.save(buf); buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="spc_measurements.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    out = io.StringIO(); w = csv.writer(out); w.writerow(MEASUREMENT_COLS)
    for _, row in df.iterrows(): w.writerow([str(row.get(c, "")) for c in MEASUREMENT_COLS])
    return send_file(io.BytesIO(out.getvalue().encode()), as_attachment=True,
                     download_name="spc_measurements.csv", mimetype="text/csv")

@app.get("/measurements/template")
@login_required
def measurement_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()

    # Sheet 1 — import template with mock rows + intentional error rows
    ws = wb.active; ws.title = "Measurement Import"
    hdrs = ["machine_code","part_number","vmc_setup","operation",
            "batch_number","sample_number","value","unit","operator","timestamp","remarks"]
    ws.append(hdrs)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    mock_rows = [
        ["VMC-01","4111","VMC Setup 1","Face Milling Dim1 (21.5mm)","BATCH-001","1","21.502","mm","Inspector","2026-10-01 08:00:00",""],
        ["VMC-01","4111","VMC Setup 1","Face Milling Dim1 (21.5mm)","BATCH-001","2","21.498","mm","Inspector","2026-10-01 08:20:00",""],
        ["VMC-01","4111","VMC Setup 1","Face Milling Dim1 (21.5mm)","BATCH-001","3","21.505","mm","Inspector","2026-10-01 08:40:00",""],
        ["VMC-01","4111","VMC Setup 1","Face Milling Dim2 (15.5mm)","BATCH-001","1","15.498","mm","Inspector","2026-10-01 09:00:00",""],
        ["VMC-01","4111","VMC Setup 1","Face Milling Dim2 (15.5mm)","BATCH-001","2","15.502","mm","Inspector","2026-10-01 09:20:00",""],
        ["VMC-01","4111","VMC Setup 1","Drilling 8.00mm","BATCH-001","1","8.001","mm","Inspector","2026-10-01 10:00:00",""],
        ["VMC-01","4111","VMC Setup 1","Drilling 8.00mm","BATCH-001","2","7.999","mm","Inspector","2026-10-01 10:20:00",""],
        ["VMC-01","4111","VMC Setup 1","Drilling 8.60mm","BATCH-001","1","8.598","mm","Inspector","2026-10-01 10:40:00",""],
        ["VMC-01","4111","VMC Setup 1","U-Drill 18.5mm","BATCH-001","1","18.503","mm","Inspector","2026-10-01 11:00:00",""],
        ["VMC-01","4111","VMC Setup 1","U-Drill 18.5mm","BATCH-001","2","18.497","mm","Inspector","2026-10-01 11:20:00",""],
        ["VMC-01","4111","VMC Setup 1","Finish Bore 18.90mm","BATCH-001","1","18.901","mm","Inspector","2026-10-01 11:40:00",""],
        ["VMC-01","4111","VMC Setup 1","Finish Bore 18.90mm","BATCH-001","2","18.899","mm","Inspector","2026-10-01 12:00:00",""],
        ["VMC-01","4111","VMC Setup 1","Finish Bore 18.90mm","BATCH-001","3","18.903","mm","Inspector","2026-10-01 12:20:00",""],
        ["VMC-01","4111","VMC Setup 1","Chamfer 30deg","BATCH-001","1","30.05","deg","Inspector","2026-10-01 12:40:00",""],
        ["VMC-01","4111","VMC Setup 2","Face Milling Dim1 (21.0mm)","BATCH-001","1","21.001","mm","Inspector","2026-10-02 08:00:00",""],
        ["VMC-01","4111","VMC Setup 2","Face Milling Dim2 (15.0mm)","BATCH-001","1","15.002","mm","Inspector","2026-10-02 08:20:00",""],
        ["VMC-01","4111","VMC Setup 2","Chamfer 30deg","BATCH-001","1","29.98","deg","Inspector","2026-10-02 08:40:00",""],
        ["VMC-01","4111","VMC Setup 3","Face Milling 20mm Cutter","BATCH-001","1","19.999","mm","Inspector","2026-10-03 08:00:00",""],
        ["VMC-01","4111","VMC Setup 3","Drill 10.8mm","BATCH-001","1","10.801","mm","Inspector","2026-10-03 08:20:00",""],
        ["VMC-01","4111","VMC Setup 3","Chamfer 45deg","BATCH-001","1","45.02","deg","Inspector","2026-10-03 08:40:00",""],
        # intentional error rows for testing the error report
        ["BAD-MACHINE","4111","VMC Setup 1","Finish Bore 18.90mm","ERR","1","18.90","mm","Inspector","2026-10-01","ERROR: bad machine"],
        ["VMC-01","UNKNOWN-PART","VMC Setup 1","Finish Bore 18.90mm","ERR","1","18.90","mm","Inspector","2026-10-01","ERROR: bad part"],
        ["VMC-01","4111","VMC Setup 1","Finish Bore 18.90mm","ERR","1","NOT_NUMBER","mm","Inspector","2026-10-01","ERROR: bad value"],
    ]
    for r in mock_rows: ws.append(r)
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for i, w in enumerate([16,12,16,28,14,12,12,8,14,22,32], 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Sheet 2 — process reference
    ref = wb.create_sheet("Outer Cover 4111 Reference")
    ref.append(["Setup","Operation","Reference Value","Unit","Notes"])
    for cell in ref[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for r in [
        ["VMC Setup 1","Face Milling","21.5 / 15.5","mm","PROVISIONAL — verify from drawing"],
        ["VMC Setup 1","Drilling","8.00 / 8.60","mm","Confirm: tool size or finished dim"],
        ["VMC Setup 1","U-Drill","18.5","mm","Confirm meaning and tolerance"],
        ["VMC Setup 1","Finish Bore","18.90","mm","PENDING: obtain LSL/USL from drawing"],
        ["VMC Setup 1","Chamfer","30","deg","No tolerance confirmed"],
        ["VMC Setup 2","Face Milling","21.00 / 15.00","mm","Verify against approved drawing"],
        ["VMC Setup 2","Chamfer","30","deg","No tolerance confirmed"],
        ["VMC Setup 3","Face Milling (cutter)","20.00","mm","Handwriting unclear — verify"],
        ["VMC Setup 3","Drill","10.8","mm","Confirm: tool size or finished dim"],
        ["VMC Setup 3","Chamfer","45","deg","No tolerance confirmed"],
    ]: ref.append(r)
    for i, w in enumerate([16,24,20,10,44], 1): ref.column_dimensions[get_column_letter(i)].width = w
    ref.freeze_panes = "A2"

    # Sheet 3 — instructions
    inst = wb.create_sheet("Read Me")
    inst.column_dimensions["A"].width = 80
    for r in [
        ["SPC Tracker v3.0 — Import Template for Outer Cover 4111"],[""],
        ["IMPORT INSTRUCTIONS"],
        ["1. Fill in the 'Measurement Import' sheet with actual inspection readings."],
        ["2. Required columns: machine_code, part_number, value"],
        ["3. machine_code must match exactly — use VMC-01"],
        ["4. part_number must match exactly — use 4111"],
        ["5. value must be a plain number (e.g. 18.902). No units in the value cell."],
        ["6. Rows 22-24 are intentional ERROR ROWS for testing. Delete them before real import."],[""],
        ["WHAT HAPPENS"],
        ["- Valid rows are imported. Invalid rows are skipped."],
        ["- A downloadable error CSV is provided after import showing each failed row,"],
        ["  the reason it failed, and a suggested correction."],[""],
        ["SPEC LIMITS — IMPORTANT"],
        ["- The reference values in this file are from a handwritten note, NOT approved tolerances."],
        ["- Do NOT enter LSL/USL until you have an approved engineering drawing or control plan."],
    ]: inst.append(r)
    for cell in inst[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")

    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name="spc_outer_cover_4111_template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ── analysis ──────────────────────────────────────────────────────────────────
@app.route("/analysis")
@login_required
def analysis():
    mc_f = request.args.get("machine_code","").strip()
    pn_f = request.args.get("part_number","").strip()
    s_f  = request.args.get("vmc_setup","").strip()
    o_f  = request.args.get("operation","").strip()
    machines_list = get_machines(); products_list = get_products()
    if not mc_f and machines_list: mc_f = machines_list[0]["code"]
    if not pn_f and products_list: pn_f = products_list[0]["part_number"]
    a, mdf = get_analysis(machine_code=mc_f or None, part_number=pn_f or None,
                          vmc_setup=s_f or None, operation=o_f or None)
    product = get_product(pn_f) if pn_f else (products_list[0] if products_list else None)
    all_df = get_measurements(); unique_setups = []; unique_ops = []
    if not all_df.empty:
        fdf = all_df.copy()
        if mc_f: fdf = fdf[fdf["machine_code"] == mc_f]
        if pn_f: fdf = fdf[fdf["part_number"] == pn_f]
        unique_setups = sorted(fdf["vmc_setup"].dropna().unique().tolist())
        unique_ops    = sorted(fdf["operation"].dropna().unique().tolist())
    values = mdf["value"].tolist() if not mdf.empty else []
    timestamps = (mdf["timestamp"].dt.strftime("%Y-%m-%d %H:%M").tolist()
                  if not mdf.empty and pd.api.types.is_datetime64_any_dtype(mdf["timestamp"]) else [])
    return render_template("analysis.html",
        machines=machines_list, products=products_list, product=product,
        analysis=a, values=values, timestamps=timestamps,
        mr_values=a["mr_values"] if a else [],
        mc_filter=mc_f, pn_filter=pn_f, setup_filter=s_f, op_filter=o_f,
        unique_setups=unique_setups, unique_ops=unique_ops, MIN_POINTS=MIN_POINTS)

# ── defects ───────────────────────────────────────────────────────────────────
@app.route("/defects", methods=["GET", "POST"])
@login_required
def defects():
    if request.method == "POST":
        action = request.form.get("_action","add")
        if action == "add":
            mc    = request.form.get("machine_code","").strip()
            pn    = request.form.get("part_number","").strip()
            dtype = request.form.get("defect_type","").strip()
            if not mc or not pn or not dtype:
                flash("Machine, product and type required.", "danger")
            else:
                add_defect({"machine_code": mc, "part_number": pn, "defect_type": dtype,
                    "severity":    request.form.get("severity","Medium"),
                    "part_ref":    request.form.get("part_ref","").strip(),
                    "description": request.form.get("description","").strip()})
                flash("Defect logged.", "success")
        elif action == "delete":
            did = request.form.get("defect_id","")
            df  = get_defects(); df = df[df["id"] != did]; save_defects(df)
            flash("Deleted.", "success")
        return redirect(url_for("defects"))
    df = get_defects()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.sort_values("timestamp", ascending=False)
    rows   = df.to_dict(orient="records") if not df.empty else []
    counts = (list(zip(df["defect_type"].value_counts().index.tolist(),
                       df["defect_type"].value_counts().values.tolist()))
              if not df.empty else [])
    return render_template("defects.html", defects=rows, defect_counts=counts,
                           machines=get_machines(), products=get_products())

# ── actions ───────────────────────────────────────────────────────────────────
@app.route("/actions", methods=["GET", "POST"])
@login_required
def actions():
    if request.method == "POST":
        action = request.form.get("_action","add")
        if action == "add":
            prob = request.form.get("problem","").strip()
            act  = request.form.get("action_text","").strip()
            if not prob or not act: flash("Problem and action required.", "danger")
            else:
                acts = get_actions()
                nid  = str(max([int(a["id"]) for a in acts if str(a.get("id","0")).isdigit()], default=0)+1)
                acts.append({"id": nid, "defect_id": request.form.get("defect_id","").strip(),
                    "problem": prob, "root_cause": request.form.get("root_cause","").strip(),
                    "action": act, "owner": request.form.get("owner","").strip(),
                    "due_date": request.form.get("due_date","").strip(),
                    "status": request.form.get("status","Open"),
                    "remarks": request.form.get("remarks","").strip()})
                save_actions(acts); flash("Action created.", "success")
        elif action == "update_status":
            aid = request.form.get("action_id",""); status = request.form.get("status","Open")
            acts = get_actions()
            for a in acts:
                if str(a["id"]) == aid: a["status"] = status; break
            save_actions(acts); flash("Status updated.", "success")
        elif action == "delete":
            aid = request.form.get("action_id","")
            save_actions([a for a in get_actions() if str(a["id"]) != aid])
            flash("Deleted.", "success")
        return redirect(url_for("actions"))
    df_def = get_defects()
    return render_template("actions.html", actions=get_actions(),
                           defect_list=df_def.to_dict(orient="records") if not df_def.empty else [])

# ── pdf report ────────────────────────────────────────────────────────────────
@app.get("/reports/spc.pdf")
@login_required
def report_pdf():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as rl_canvas
    mc_f = request.args.get("machine_code",""); pn_f = request.args.get("part_number","")
    a, mdf = get_analysis(machine_code=mc_f or None, part_number=pn_f or None)
    machine = get_machine(mc_f) if mc_f else None
    product = get_product(pn_f) if pn_f else None
    buf = io.BytesIO(); c = rl_canvas.Canvas(buf, pagesize=A4); W, H = A4
    c.setFillColorRGB(.04,.13,.22); c.rect(0,H-80,W,80,fill=1,stroke=0)
    c.setFillColorRGB(1,1,1); c.setFont("Helvetica-Bold",18)
    c.drawString(40,H-38,"SPC TRACKER — Quality Report")
    c.setFont("Helvetica",10)
    c.drawString(40,H-56,f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    y = H-105; c.setFillColorRGB(.1,.1,.1); c.setFont("Helvetica-Bold",12)
    c.drawString(40,y,f"Machine: {machine['code']+' — '+machine['name'] if machine else mc_f or 'All'}")
    y -= 20; c.setFont("Helvetica",10)
    c.drawString(40,y,f"Product: {product['name']+' ('+product['part_number']+')' if product else pn_f or 'All'}")
    y -= 20
    if a:
        c.drawString(40,y,f"Measurements analysed: {a['n']}"); y -= 18
        for k,v in [("Mean",f"{a['mean']:.5f}"),("Std Dev",f"{a['std']:.5f}"),
                    ("UCL",f"{a['ucl']:.5f}"),("LCL",f"{a['lcl']:.5f}")]:
            c.drawString(40,y,f"{k}: {v}"); y -= 16
        if a.get("spec_known"):
            for k,v in [("Cp",f"{a['cp']:.4f}" if a.get('cp') else "N/A"),
                        ("Cpk",f"{a['cpk']:.4f}" if a.get('cpk') else "N/A"),
                        ("In-spec %",f"{a['in_spec_pct']:.2f}%")]:
                c.drawString(40,y,f"{k}: {v}"); y -= 16
        y -= 10; c.setFont("Helvetica-Bold",11)
        if a.get("insufficient"):
            c.setFillColorRGB(.6,.4,0); c.drawString(40,y,"INSUFFICIENT DATA")
        elif a["out_control"]:
            c.setFillColorRGB(.7,.1,.1); c.drawString(40,y,f"OUT OF CONTROL — {len(a['out_control'])} point(s)")
        else:
            c.setFillColorRGB(.04,.5,.2); c.drawString(40,y,"IN CONTROL")
    else:
        c.setFont("Helvetica",11); c.setFillColorRGB(.5,.1,.1)
        c.drawString(40,y,"No measurements found for selected filter.")
    c.setFont("Helvetica",8); c.setFillColorRGB(.5,.5,.5)
    c.drawString(40,28,"SPC Tracker v3.0 — Production Quality Monitoring")
    c.save(); buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="spc_report.pdf", mimetype="application/pdf")

# ── entry ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    with app.app_context():
        seed_initial_data()
    app.run(host="127.0.0.1", port=5001, debug=True, use_reloader=False)
