"""
Vendor & Run Logger Service
Stores reconciliation history per GSTIN in data/ folder next to .exe
"""

import json
import os
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
import pandas as pd

logger = logging.getLogger(__name__)

def get_data_dir() -> Path:
    """Get data directory next to .exe or script."""
    import sys
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller .exe — use folder next to the .exe
        base = Path(os.path.dirname(sys.executable))
    else:
        # Running as normal Python script
        base = Path(os.path.dirname(os.path.abspath(__file__)))
    data_dir = base / 'data'
    data_dir.mkdir(exist_ok=True)
    return data_dir

def get_gstin_dir(gstin: str) -> Path:
    """Get per-GSTIN directory."""
    safe = gstin.strip().replace('/', '_').replace('\\', '_') or 'UNKNOWN'
    d = get_data_dir() / safe
    d.mkdir(exist_ok=True)
    return d

# ── Run Log ────────────────────────────────────────────────────────────

def save_run_log(gstin: str, summary: Dict, books_filename: str, ims_filename: str,
                  date_from: Optional[str] = None, date_to: Optional[str] = None):
    """Append one run entry to run_log.json for this GSTIN."""
    path = get_gstin_dir(gstin) / 'run_log.json'
    runs = []
    if path.exists():
        try:
            runs = json.loads(path.read_text(encoding='utf-8'))
        except:
            runs = []

    sc = summary.get('status_counts', {})
    entry = {
        'run_id':         datetime.now().strftime('%Y%m%d_%H%M%S'),
        'timestamp':      datetime.now().strftime('%d-%m-%Y %H:%M:%S'),
        'gstin':          gstin,
        'return_period':  summary.get('return_period', '—'),
        'books_file':     books_filename,
        'ims_file':       ims_filename,
        'date_from':      date_from or '',
        'date_to':        date_to or '',
        'books_records':  int(summary.get('books_records', 0)),
        'ims_records':    int(summary.get('ims_total_records', 0)),
        'fully_reconciled': int(sc.get('Fully Reconciled', 0)),
        'missing_ims':    int(sc.get('Missing in IMS', 0)),
        'missing_books':  int(sc.get('Missing in Books', 0)),
        'tax_mismatch':   int(sc.get('Tax Type Mismatch', 0)),
        'gst_mismatch':   int(sc.get('GST Amount Mismatch', 0)),
        'non_gst':        int(sc.get('Non-GST Vendor', 0)),
        'match_rate':     summary.get('match_rate', 0),
        'itc_at_risk':    round(float(summary.get('status_values', {}).get('Missing in IMS', {}).get('gst', 0)), 2),
    }
    runs.append(entry)
    path.write_text(json.dumps(runs, indent=2, ensure_ascii=False), encoding='utf-8')
    logger.info(f"Run log saved → {path}")
    return entry

def get_run_log(gstin: str) -> List[Dict]:
    """Get all run history for a GSTIN."""
    path = get_gstin_dir(gstin) / 'run_log.json'
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except:
        return []

def get_all_gstins() -> List[str]:
    """List all GSTINs that have logs."""
    data_dir = get_data_dir()
    return [d.name for d in data_dir.iterdir() if d.is_dir() and d.name != '__pycache__']

# ── Vendor History Log ─────────────────────────────────────────────────

def save_vendor_history(gstin: str, vendor_summary_df: pd.DataFrame,
                         return_period: str, run_id: str):
    """Update vendor_history.json with latest run data per vendor."""
    if vendor_summary_df is None or vendor_summary_df.empty:
        return

    path = get_gstin_dir(gstin) / 'vendor_history.json'
    history = {}
    if path.exists():
        try:
            history = json.loads(path.read_text(encoding='utf-8'))
        except:
            history = {}

    for _, row in vendor_summary_df.iterrows():
        v_gstin = str(row.get('GSTIN', '')).strip()
        if not v_gstin or len(v_gstin) < 15:
            continue

        if v_gstin not in history:
            history[v_gstin] = {
                'vendor_name': str(row.get('Vendor Name', '')),
                'gstin': v_gstin,
                'state': str(row.get('State', '')),
                'runs': []
            }

        history[v_gstin]['vendor_name'] = str(row.get('Vendor Name', ''))
        history[v_gstin]['runs'].append({
            'run_id':         run_id,
            'return_period':  return_period,
            'total_invoices': int(row.get('Total Invoices', 0)),
            'matched':        int(row.get('Matched', 0)),
            'match_rate':     int(row.get('Match Rate (%)', 0)),
            'missing_ims':    int(row.get('Missing in IMS', 0)),
            'tax_mismatch':   int(row.get('Tax Type Mismatch', 0)),
            'itc_at_risk':    float(row.get('ITC at Risk (₹)', 0) or 0),
            'filing_pattern': str(row.get('Filing Pattern', '')),
            'avg_delay':      str(row.get('Avg Filing Delay', '')),
            'credit_notes':   int(row.get('Credit Notes', 0)),
            'reversal_rate':  int(row.get('Reversal Rate (%)', 0)),
            'risk_level':     str(row.get('Risk Level', '')),
        })

    path.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding='utf-8')
    logger.info(f"Vendor history saved → {path} ({len(history)} vendors)")

def save_pending_invoices(gstin: str, pending: List[Dict]):
    """
    Save invoices that were Missing in IMS this period.
    These will be cross-checked in future runs for carry-forward resolution.
    """
    path = get_gstin_dir(gstin) / 'pending_invoices.json'
    path.write_text(
        json.dumps(pending, indent=2, default=str, ensure_ascii=False),
        encoding='utf-8'
    )
    logger.info(f"Pending invoices saved → {path} ({len(pending)} entries)")


def load_pending_invoices(gstin: str) -> List[Dict]:
    """
    Load pending invoices saved from previous runs.
    Returns empty list if no file exists (first run — nothing to carry forward).
    """
    path = get_gstin_dir(gstin) / 'pending_invoices.json'
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception as e:
        logger.warning(f"Could not load pending invoices for {gstin}: {e}")
        return []


def get_vendor_history(gstin: str) -> Dict:
    """Get vendor history for a GSTIN."""
    path = get_gstin_dir(gstin) / 'vendor_history.json'
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except:
        return {}

def get_vendor_trends(gstin: str) -> List[Dict]:
    """
    Build vendor trend analysis from history.
    Returns list of vendors with trend indicators.
    """
    history = get_vendor_history(gstin)
    trends = []

    for v_gstin, vdata in history.items():
        runs = vdata.get('runs', [])
        if not runs:
            continue

        latest = runs[-1]
        total_runs = len(runs)

        # Filing pattern consistency
        patterns = [r.get('filing_pattern', '') for r in runs]
        qrmp_count = sum(1 for p in patterns if 'QRMP' in p or 'Quarterly' in p)
        delayed_count = sum(1 for p in patterns if 'Delayed' in p)
        timely_count = sum(1 for p in patterns if 'Timely' in p)

        if total_runs >= 2:
            miss_rates = [r.get('missing_ims', 0) / max(r.get('total_invoices', 1), 1) for r in runs]
            miss_trend = '📈 Worsening' if miss_rates[-1] > miss_rates[0] else ('📉 Improving' if miss_rates[-1] < miss_rates[0] else '➡ Stable')
        else:
            miss_trend = '— First run'

        # Overall risk across runs
        risk_levels = [r.get('risk_level', '') for r in runs]
        high_count = sum(1 for r in risk_levels if '🔴' in r)
        if high_count >= total_runs // 2:
            overall_risk = '🔴 Consistently High'
        elif high_count > 0:
            overall_risk = '🟡 Occasionally High'
        else:
            overall_risk = '🟢 Consistently Low'

        # Reversal pattern
        reversals = [r.get('reversal_rate', 0) for r in runs]
        avg_reversal = round(sum(reversals) / len(reversals)) if reversals else 0

        trends.append({
            'Vendor Name':        vdata.get('vendor_name', ''),
            'GSTIN':              v_gstin,
            'State':              vdata.get('state', ''),
            'Total Runs':         total_runs,
            'Last Period':        latest.get('return_period', ''),
            'Last Match Rate (%)': latest.get('match_rate', 0),
            'Missing IMS (Last)': latest.get('missing_ims', 0),
            'ITC at Risk (Last ₹)': latest.get('itc_at_risk', 0),
            'Missing Trend':      miss_trend,
            'Filing Pattern':     latest.get('filing_pattern', ''),
            'QRMP Runs':          qrmp_count,
            'Delayed Runs':       delayed_count,
            'Timely Runs':        timely_count,
            'Avg Reversal Rate (%)': avg_reversal,
            'Overall Risk':       overall_risk,
        })

    # Sort by risk
    risk_order = {'🔴 Consistently High': 0, '🟡 Occasionally High': 1, '🟢 Consistently Low': 2}
    trends.sort(key=lambda x: risk_order.get(x['Overall Risk'], 3))
    return trends
