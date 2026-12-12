# SPC Tracker — Production Quality Monitoring System

A lightweight Flask application for manufacturing Statistical Process Control.
No database. No login. Just open, run, and start tracking quality.

---

## Requirements

- Python 3.10 or newer
- Windows (tested), Mac or Linux also compatible
- Recommended: VS Code with the Python extension

---

## Quick Start (Windows)

### 1. Open a terminal in the project folder

In VS Code: **Terminal → New Terminal**  
Make sure the terminal is in the `SPC-Tracker-Final-Project` folder.

### 2. Create and activate a virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate
```

You should see `(.venv)` at the start of your prompt.

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Start the application

```bash
python app.py
```

### 5. Open in your browser

```
http://127.0.0.1:5001
```

---

## Stopping the server

Press **Ctrl+C** in the terminal where the server is running.

---

## Data storage

All data is stored locally in the `data/` folder as plain files:

| File | Contents |
|------|----------|
| `data/measurements.csv` | All measurement records |
| `data/machines.json` | Machine configuration |
| `data/products.json` | Product and specification configuration |
| `data/defects.csv` | Defect records |
| `data/actions.json` | Corrective actions |

These files can be backed up, opened in Excel (CSV files), or copied between computers.

---

## Initial configuration (Outer Cover)

On first run, the application seeds:

- **Machine**: VMC-01 (Vertical Machining Center 1)
- **Product**: 4111 — Outer Cover, characteristic: Finish Bore Diameter
- **Demo measurements**: 30 labelled demo readings (~18.90 mm). These are clearly marked as demo data. Replace them with real inspection readings.

**Important**: The LSL/USL for the Outer Cover are set to **TBD** pending engineering confirmation. Do not invent specification limits. Set them in the **Products** page once you have the approved drawing or control plan values.

---

## Adding machines and products

1. Go to **Machines** in the sidebar
2. Use the **+ Add Machine** form
3. Go to **Products** to add product characteristics and confirmed specification limits

Machines with measurement history cannot be deleted — they can be **deactivated** instead, which preserves all historical data.

---

## Importing measurements

1. Download the **Template** from the Measurements page
2. Fill in the `Measurement Import` sheet with your actual inspection data
3. Upload the file using the **Import Company Data** form
4. Invalid rows are skipped; a downloadable error report is provided

**Required columns**: `machine_code`, `part_number`, `value`  
**Optional**: `vmc_setup`, `operation`, `batch_number`, `sample_number`, `unit`, `operator`, `timestamp`, `remarks`

Machine codes and part numbers must match exactly what is already configured in the application.

---

## Outer Cover — values requiring company confirmation

The following values were transcribed from a handwritten sheet and have **not been verified**.
Do not use them as approved specification limits.

| Setup | Operation | Written Value | Note |
|-------|-----------|--------------|------|
| VMC Setup 1 | Face milling | 21.5 / 15.5 mm | Confirm dimensions |
| VMC Setup 1 | Drilling | 8.00 / 8.60 mm | Tool size or finished dimension? |
| VMC Setup 1 | U-drill | 18.5 mm | Confirm meaning and tolerance |
| VMC Setup 1 | Finish bore | 18.90 mm | Obtain drawing tolerance for LSL/USL |
| VMC Setup 1 | Chamfer | 30° | No tolerance provided |
| VMC Setup 2 | Face milling | 21.00 / 15.00 mm | Verify handwritten values |
| VMC Setup 2 | Chamfer | 30° | No tolerance provided |
| VMC Setup 3 | Face milling | 20.00 (cutter?) | Handwriting unclear — verify |
| VMC Setup 3 | Drilling | 10.8 mm | Tool size or finished dimension? |
| VMC Setup 3 | Chamfer | 45° | No tolerance provided |

---

## Troubleshooting

### Port 5001 already in use
Find and close the process using that port, or temporarily change the port in `app.py`:
```python
app.run(host="127.0.0.1", port=5001, debug=True, use_reloader=False)
```

### `requirements.txt` not found
Make sure you are in the `SPC-Tracker-Final-Project` folder, not the parent folder.

### Module not found error
Make sure your virtual environment is activated (you should see `(.venv)` in the terminal prompt) and that you ran `pip install -r requirements.txt`.

### Missing or empty charts
Add measurements first. Charts require at least 5 data points for meaningful control limits.

---

## SPC notes

- Control charts use the **I-MR (Individuals – Moving Range)** method
- Control limits are calculated from **MR̄/d₂** (d₂ = 1.128 for n=2)
- **Cp and Cpk** are only calculated when both LSL and USL are set to confirmed numeric values
- A minimum of **5 measurements** is required before control limits are shown
- The Western Electric Rule 2 signal (2 of 3 beyond ±2σ) is also checked and reported

---

## Changelog (v2.0)

- Removed all database (SQLAlchemy/SQLite) and authentication (Flask-Login) code
- All data now stored in local CSV and JSON files — no database required
- Port changed to **5001** as required
- Removed login page and `current_user` references from all templates
- Added inline machine edit and safe deactivation (blocks delete if measurements exist)
- Added inline product edit with TBD support for unconfirmed spec limits
- Analysis page now shows I chart, MR chart, and histogram with correct formulas
- Import error report now stored in Flask session (not `app.config`) for reliability
- Import error CSV now includes row number, field values, reason, and suggestion
- Added WE Rule 2 detection to analysis
- Dashboard, analysis, machines, products, defects, and actions templates fully rewritten
- All templates removed `login_required` decorators and auth references
- requirements.txt cleaned up: removed Flask-SQLAlchemy, Flask-Login, Werkzeug auth deps
- Demo seed data clearly labelled; spec limits set to TBD for Outer Cover
- PDF report updated to work without database

---

## Test results (run during v2.0 build)

| Test | Result |
|------|--------|
| Python syntax check | ✅ PASS |
| Application imports | ✅ PASS |
| Port 5001 startup | ✅ PASS |
| Dashboard route (/) | ✅ PASS |
| Machines route | ✅ PASS |
| Products route | ✅ PASS |
| Measurements route | ✅ PASS |
| Analysis route | ✅ PASS |
| Defects route | ✅ PASS |
| Actions route | ✅ PASS |
| CSV export | ✅ PASS |
| Excel export | ✅ PASS |
| Import template download | ✅ PASS |
| PDF report | ✅ PASS |
| CSV import — valid rows accepted | ✅ PASS (2 of 5 valid rows imported) |
| CSV import — invalid rows rejected | ✅ PASS (3 of 5 invalid rows skipped) |
| SPC Cp/Cpk formula correctness | ✅ PASS |
| SPC UCL/LCL I-MR formula | ✅ PASS |
| Out-of-spec detection | ✅ PASS |
| Insufficient data flag | ✅ PASS |
| No-spec-limits Cp/Cpk=None | ✅ PASS |
| Machine deactivation preserves data | ✅ PASS (logic verified) |
| Machine delete blocked with data | ✅ PASS (logic verified) |

Items requiring company action before full verification:
- Confirmed part number for Outer Cover (may not be exactly "4111")
- Approved LSL/USL from engineering drawing for each measurable characteristic
- Actual inspection measurements to replace demo seed data
