"""
GST Reconciliation Logic Module.
Implements the matching and comparison logic between Books and IMS data.
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from datetime import timedelta
import logging

logger = logging.getLogger(__name__)

# Tolerance for GST amount comparison (in INR)
GST_TOLERANCE = 1.0

# Date matching window (days)
DATE_WINDOW = 1

# ITC mismatch auto-flag thresholds (configurable)
# Flag if absolute ITC diff exceeds this amount (INR) OR % of total GST exceeds pct threshold
ITC_FLAG_THRESHOLD_ABS = 10_000   # Rs. 10,000
ITC_FLAG_THRESHOLD_PCT = 0.05     # 5 %



def get_missing_in_books_action(invoice_date, return_period: str) -> str:
    """
    Return a date-aware CA action for Missing in Books invoices.
    
    Logic:
    - Future / next month invoices  → may not be booked yet
    - Same month as recon period    → standard locate & post
    - 1-2 months old                → likely missed — check & post
    - 3+ months old                 → old invoice — amendment needed
    """
    import pandas as pd
    from datetime import datetime

    try:
        inv_dt = pd.to_datetime(invoice_date, errors='coerce')
        if pd.isna(inv_dt):
            return 'Locate invoice in ERP; post if missing; reverse ITC if not claimable'

        # Parse return period (e.g. "Jan 2026")
        recon_dt = None
        if return_period and return_period != '—':
            try:
                recon_dt = datetime.strptime(return_period, '%b %Y')
            except:
                pass

        if recon_dt is None:
            return 'Locate invoice in ERP; post if missing; reverse ITC if not claimable'

        # Calculate month difference (invoice relative to recon period)
        diff_months = (inv_dt.year - recon_dt.year) * 12 + (inv_dt.month - recon_dt.month)

        if diff_months > 0:
            # Invoice is dated AFTER the reconciliation period (future month)
            return f'Invoice dated {inv_dt.strftime("%b %Y")} — may not be booked yet; verify in next period'
        elif diff_months == 0:
            # Same month as reconciliation period
            return 'Invoice in current period — locate in ERP; post if missing; reverse ITC if not claimable'
        elif diff_months >= -2:
            # 1-2 months old
            return f'Invoice from {inv_dt.strftime("%b %Y")} — likely missed entry; post immediately or reverse ITC'
        else:
            # 3+ months old
            return f'Old invoice ({inv_dt.strftime("%b %Y")}) — check if already posted under different period; file amendment if required'

    except Exception:
        return 'Locate invoice in ERP; post if missing; reverse ITC if not claimable'


def _is_invoice_in_period(inv_date, return_period: str):
    """
    Check if an invoice date falls within the IMS reconciliation period.

    Returns:
        True  — invoice is in the reconciliation month (should appear in this IMS)
        None  — period unknown or date unparseable (don't filter, keep as-is)
        False — invoice is from a different month (should be in a different period's IMS)

    Logic:
        - IMS portal data is always for a specific month (e.g. Feb 2026)
        - Invoices dated in that month → expected in this IMS
        - Invoices dated in other months → not expected in this IMS
        - We allow ±0 tolerance — if vendor filed late, carry-forward will catch it
    """
    import pandas as pd
    from datetime import datetime

    if not return_period or return_period in ('—', '', 'Unknown'):
        return None  # Period unknown — don't filter

    try:
        recon_dt = datetime.strptime(return_period.strip(), '%b %Y')
    except Exception:
        try:
            recon_dt = datetime.strptime(return_period.strip(), '%B %Y')
        except Exception:
            return None  # Can't parse period

    try:
        inv_dt = pd.to_datetime(inv_date, errors='coerce')
        if pd.isna(inv_dt):
            return None  # Can't parse date — don't filter
        # Invoice is in-period if year and month match
        return inv_dt.year == recon_dt.year and inv_dt.month == recon_dt.month
    except Exception:
        return None


def _fmt_date(dt) -> str:
    """Format a date value to DD-MM-YYYY string safely."""
    try:
        import pandas as pd
        d = pd.to_datetime(dt, errors='coerce')
        if pd.isna(d):
            return str(dt)
        return d.strftime('%d-%m-%Y')
    except Exception:
        return str(dt)


def reconcile_data(books_df: pd.DataFrame, ims_df: pd.DataFrame, ims_metadata: Optional[Dict[str, str]] = None) -> Tuple[pd.DataFrame, Dict]:
    """
    Reconcile Books data against IMS data.
    
    Args:
        books_df: DataFrame from books_loader
        ims_df: DataFrame from ims_loader
        
    Returns:
        Tuple of (reconciliation results DataFrame, summary statistics)
    """
    results = []
    
    def normalize_invoice(inv):
        """Normalize invoice number for flexible matching."""
        inv = str(inv).strip().upper()
        inv = inv.replace(' ', '').replace('-', '').replace('/', '')
        # Remove leading zeros
        inv = inv.lstrip('0') or '0'
        # If it's a float like 123.0, convert to int string
        try:
            inv = str(int(float(inv)))
        except:
            pass
        return inv

    ims_by_invoice = {}
    ims_by_invoice_normalized = {}
    for idx, row in ims_df.iterrows():
        inv_no = str(row['Invoice_No']).strip().upper()
        inv_normalized = normalize_invoice(inv_no)
        if inv_no not in ims_by_invoice:
            ims_by_invoice[inv_no] = []
        ims_by_invoice[inv_no].append(row)
        if inv_normalized not in ims_by_invoice_normalized:
            ims_by_invoice_normalized[inv_normalized] = []        
        ims_by_invoice_normalized[inv_normalized].append(row)
    
    # Track which IMS invoices have been matched
    matched_ims_invoices = set()
    
    # Process each Books record
    for idx, books_row in books_df.iterrows():
        inv_no = str(books_row['Invoice_No']).strip().upper()
        # Skip IMS matching for Non-GST vendors
        if 'Is_GST_Vendor' in books_row and not books_row['Is_GST_Vendor']:
                inv_date   = books_row.get('Date')
                ims_period = (ims_metadata.get('return_period', '') if ims_metadata else '') or ''
                in_period  = _is_invoice_in_period(inv_date, ims_period)
                # Non-GST invoices from other months don't belong in this period's report — skip
                if in_period is False:
                    continue
                result = {
                    'Invoice_No': books_row['Invoice_No'],
                    'Vendor_Name': books_row['Vendor_Name'],
                    'Source': 'Books',
                    'Books_Amount': books_row.get('Taxable_Value', 0),
                    'Books_CGST': books_row.get('CGST', 0),
                    'Books_SGST': books_row.get('SGST', 0),
                    'Books_IGST': books_row.get('IGST', 0),
                    'Books_Date': books_row.get('Date'),
                    'Books_GSTIN': books_row.get('GSTIN', ''),
                    'IMS_Taxable_Value': 0,
                    'IMS_CGST': 0,
                    'IMS_SGST': 0,
                    'IMS_IGST': 0,
                    'IMS_Date': None,
                    'IMS_GSTIN': '',
                    'Amount_Diff': 0,
                    'CGST_Diff': 0,
                    'SGST_Diff': 0,
                    'IGST_Diff': 0,
                    'Status': 'Non-GST Vendor',
                    'GST_Status': 'Not Applicable',
                    'Reason': 'Vendor has no valid GSTIN - not expected in IMS',
                    'Action_Required': 'No action required',
                    'Match_Level': 'Skipped',
                    'IMS_Action_Status': 'Not Applicable',
                }
                results.append(result)
                continue

        _b_cgst = books_row.get('CGST', 0)
        _b_sgst = books_row.get('SGST', 0)
        _b_igst = books_row.get('IGST', 0)
        _b_taxable = books_row.get('Taxable_Value', 0)
        result = {
            'Invoice_No': books_row['Invoice_No'],
            'Vendor_Name': books_row['Vendor_Name'],
            'Source': 'Books',
            'Books_Amount': _b_taxable,
            'Books_CGST': _b_cgst,
            'Books_SGST': _b_sgst,
            'Books_IGST': _b_igst,
            'Books_Date': books_row.get('Date'),
            'Books_GSTIN': books_row.get('GSTIN', ''),
            'GST_Rate': _derive_gst_rate(_b_cgst, _b_sgst, _b_igst, _b_taxable),
            'IMS_Taxable_Value': 0,
            'IMS_CGST': 0,
            'IMS_SGST': 0,
            'IMS_IGST': 0,
            'IMS_Date': None,
            'IMS_GSTIN': '',
            'Amount_Diff': 0,
            'CGST_Diff': 0,
            'SGST_Diff': 0,
            'IGST_Diff': 0,
            'Status': '',
            'GST_Status': '',
            'Reason': '',
            'Action_Required': '',
            'Match_Level': '',
            'IMS_Action_Status': ''
        }
        
        # Look for match in IMS
        inv_no_normalized = normalize_invoice(inv_no)
        ims_matches = ims_by_invoice.get(inv_no) or ims_by_invoice_normalized.get(inv_no_normalized)
        if ims_matches:
            best_match = None
            best_match_level = None
            
            for ims_row in ims_matches:
                # Check date proximity
                books_date = books_row.get('Date')
                ims_date = ims_row.get('Date')
                
                date_match = False
                date_diff_days = None
                
                if pd.notna(books_date) and pd.notna(ims_date):
                    try:
                        date_diff = abs((pd.to_datetime(books_date) - pd.to_datetime(ims_date)).days)
                        date_diff_days = date_diff
                        date_match = date_diff <= DATE_WINDOW
                    except:
                        date_match = True  # If dates can't be compared, don't penalize
                else:
                    date_match = True  # Missing dates - don't penalize
                
                if date_match:
                    best_match = ims_row
                    best_match_level = 'Invoice + Date'
                    break
                elif best_match is None:
                    best_match = ims_row
                    best_match_level = 'Invoice Only'
            
            if best_match is not None:
                # Mark this IMS invoice as matched
                matched_ims_invoices.add((inv_no, str(best_match.get('GSTIN', ''))))
                
                # Populate IMS values
                result['IMS_Taxable_Value'] = best_match.get('Taxable_Value', 0)
                result['IMS_CGST'] = best_match.get('CGST', 0)
                result['IMS_SGST'] = best_match.get('SGST', 0)
                result['IMS_IGST'] = best_match.get('IGST', 0)
                result['IMS_Date'] = best_match.get('Date')
                result['IMS_GSTIN'] = best_match.get('GSTIN', '')
                result['Match_Level'] = best_match_level
                result['IMS_Action_Status'] = str(best_match.get('IMS_Action_Status', '')).strip()
                if result['IMS_Action_Status'] in ('', 'Unknown', 'nan', 'None'):
                    result['IMS_Action_Status'] = 'N/A'

                # Calculate differences
                result['Amount_Diff'] = result['Books_Amount'] - result['IMS_Taxable_Value']
                result['CGST_Diff'] = result['Books_CGST'] - result['IMS_CGST']
                result['SGST_Diff'] = result['Books_SGST'] - result['IMS_SGST']
                result['IGST_Diff'] = result['Books_IGST'] - result['IMS_IGST']
                
                # Determine GST status
                gst_status, reason, action = evaluate_gst_match(result)
                result['GST_Status'] = gst_status
                result['Reason'] = reason
                result['Action_Required'] = action

                # ── STATUS PRIORITY RULES (bulletproof) ──────────────
                # Rule 1: Tax Type Mismatch always wins — most critical issue
                # Rule 2: GST Amount Mismatch wins over date difference
                # Rule 3: Date Difference only when GST is actually fine
                # Rule 4: Fully Reconciled only when both invoice+date match AND GST matches

                if gst_status == 'Tax Type Mismatch':
                    result['Status'] = 'Tax Type Mismatch'

                elif gst_status == 'GST Amount Mismatch':
                    result['Status'] = 'GST Amount Mismatch'
                    # Auto-flag large ITC mismatches for CA audit attention
                    _cgst_d = abs(result.get('CGST_Diff', 0) or 0)
                    _sgst_d = abs(result.get('SGST_Diff', 0) or 0)
                    _igst_d = abs(result.get('IGST_Diff', 0) or 0)
                    _total_itc_diff = _cgst_d + _sgst_d + _igst_d
                    _total_gst_books = (
                        abs(result.get('Books_CGST', 0) or 0)
                        + abs(result.get('Books_SGST', 0) or 0)
                        + abs(result.get('Books_IGST', 0) or 0)
                    )
                    _pct = (_total_itc_diff / _total_gst_books) if _total_gst_books else 0
                    if _total_itc_diff >= ITC_FLAG_THRESHOLD_ABS or _pct >= ITC_FLAG_THRESHOLD_PCT:
                        result['ITC_Flag'] = 'HIGH' if _total_itc_diff >= ITC_FLAG_THRESHOLD_ABS else 'MEDIUM'
                        result['ITC_Diff_Amount'] = round(_total_itc_diff, 2)
                        result['ITC_Diff_Pct'] = round(_pct * 100, 2)
                    else:
                        result['ITC_Flag'] = ''
                        result['ITC_Diff_Amount'] = round(_total_itc_diff, 2)
                        result['ITC_Diff_Pct'] = round(_pct * 100, 2)

                elif gst_status == 'GST Matched':
                    if best_match_level == 'Invoice + Date':
                        # Perfect match — invoice, date, AND GST all correct
                        result['Status'] = 'Fully Reconciled'
                    else:
                        # Invoice matches, GST matches, but date is outside window
                        # Still a reconciliation concern — flag for date verification
                        result['Status'] = 'Date Difference'
                        result['Reason'] = (
                            f'Invoice matched and GST matches, but invoice date differs '
                            f'by more than {DATE_WINDOW} day(s) — verify date in ERP'
                        )
                        result['Action_Required'] = 'Confirm correct invoice date with vendor'

                else:
                    # Fallback — should not normally reach here
                    result['Status'] = gst_status
        else:
            # No match found in IMS.
            # Only flag as "Missing in IMS" if the invoice date is within the IMS period.
            # If the invoice is from a different month it belongs to that period's run — skip it.
            inv_date   = books_row.get('Date')
            ims_period = (ims_metadata.get('return_period', '') if ims_metadata else '') or ''
            in_period  = _is_invoice_in_period(inv_date, ims_period)

            if in_period is False:
                # Invoice is from a different month — skip entirely, do not append to results
                continue

            result['Status'] = 'Missing in IMS'
            result['GST_Status'] = 'Not Applicable'
            result['Reason'] = 'Invoice not found in GST portal IMS data'
            result['Action_Required'] = 'Follow up with vendor to file/amend'
            result['Match_Level'] = 'No Match'

        results.append(result)
    
    # Find IMS records not in Books

    books_invoice_nos = {str(r['Invoice_No']).strip().upper() for r in results}

    for idx, ims_row in ims_df.iterrows():
        inv_no = str(ims_row['Invoice_No']).strip().upper()
        gstin = str(ims_row.get('GSTIN', ''))
        
        if (inv_no, gstin) not in matched_ims_invoices:
            # Check if invoice exists in books at all
            if inv_no not in books_invoice_nos:
                result = {
                    'Invoice_No': ims_row['Invoice_No'],
                    'Vendor_Name': ims_row.get('Vendor_Name', 'Unknown'),
                    'Source': 'IMS',
                    'Books_Amount': 0,
                    'Books_CGST': 0,
                    'Books_SGST': 0,
                    'Books_IGST': 0,
                    'Books_Date': None,
                    'Books_GSTIN': '',
                    'IMS_Taxable_Value': ims_row.get('Taxable_Value', 0),
                    'IMS_CGST': ims_row.get('CGST', 0),
                    'IMS_SGST': ims_row.get('SGST', 0),
                    'IMS_IGST': ims_row.get('IGST', 0),
                    'IMS_Date': ims_row.get('Date'),
                    'IMS_GSTIN': gstin,
                    'Amount_Diff': 0 - ims_row.get('Taxable_Value', 0),
                    'CGST_Diff': 0,
                    'SGST_Diff': 0,
                    'IGST_Diff': 0,
                    'Status': 'Missing in Books',
                    'GST_Status': 'Not Applicable',
                    'Reason': 'Invoice found in IMS but not in Books/ERP — check if already posted',
                    'Action_Required': get_missing_in_books_action(
                        ims_row.get('Date'),
                        ims_metadata.get('return_period', '') if ims_metadata else ''
                    ),
                    'Match_Level': 'No Match',
                    'IMS_Action_Status': 'N/A',
                }
                results.append(result)
    
    # Create DataFrame
    results_df = pd.DataFrame(results)

    # Build summary BEFORE carry-forward block so it can be updated in-place
    summary = calculate_summary(results_df)

    # ── Carry-Forward Check ──────────────────────────────────────────────────
    # Load invoices that were Missing in IMS in prior periods for this GSTIN.
    # Check if they now appear in the current IMS — if yes, they're resolved.
    # If still missing, escalate. Either way, add them to this run's results.
    try:
        from logger_service import load_pending_invoices, save_pending_invoices

        cf_gstin      = (ims_metadata.get('gstin', '')        if ims_metadata else '') or ''
        cf_period     = (ims_metadata.get('return_period', '') if ims_metadata else '') or ''
        prior_pending = load_pending_invoices(cf_gstin) if cf_gstin else []

        carry_forward_rows = []
        still_pending      = []

        for inv in prior_pending:
            inv_no_raw  = str(inv.get('invoice_no', '')).strip().upper()
            inv_no_norm = normalize_invoice(inv_no_raw)
            months_pend = int(inv.get('months_pending', 1)) + 1

            found_in_ims = (
                inv_no_raw  in ims_by_invoice or
                inv_no_norm in ims_by_invoice_normalized
            )

            cf_row = {
                'Invoice_No':       inv.get('invoice_no', ''),
                'Vendor_Name':      inv.get('vendor_name', ''),
                'Source':           'Carry Forward',
                'Books_Amount':     float(inv.get('books_amount', 0) or 0),
                'Books_CGST':       float(inv.get('books_cgst',   0) or 0),
                'Books_SGST':       float(inv.get('books_sgst',   0) or 0),
                'Books_IGST':       float(inv.get('books_igst',   0) or 0),
                'Books_Date':       inv.get('books_date'),
                'Books_GSTIN':      inv.get('vendor_gstin', ''),
                'IMS_Taxable_Value': 0,
                'IMS_CGST':          0,
                'IMS_SGST':          0,
                'IMS_IGST':          0,
                'IMS_Date':          None,
                'IMS_GSTIN':         inv.get('vendor_gstin', ''),
                'Amount_Diff':       0,
                'CGST_Diff':         0,
                'SGST_Diff':         0,
                'IGST_Diff':         0,
                'GST_Status':        'Carry Forward',
                'Match_Level':       'Carry Forward',
                'IMS_Action_Status': 'N/A',
                'First_Missing_Period': inv.get('first_missing_period', ''),
                'Months_Pending':    months_pend,
            }

            if found_in_ims:
                delay = months_pend - 1
                cf_row['Status']          = 'Carry Forward — Now Filed'
                cf_row['Reason']          = (
                    f'Was missing since {inv.get("first_missing_period","?")} '
                    f'({delay} month(s) delay) — vendor has now filed on portal'
                )
                cf_row['Action_Required'] = 'Verify ITC claim is claimable — invoice now visible on portal'
            else:
                cf_row['Status']          = 'Carry Forward — Still Pending'
                cf_row['Reason']          = (
                    f'First missing in {inv.get("first_missing_period","?")} — '
                    f'still not filed after {months_pend} consecutive period(s)'
                )
                cf_row['Action_Required'] = (
                    f'Escalate immediately — vendor has not filed for '
                    f'{months_pend} period(s). Consider reversing ITC.'
                )
                still_pending.append({
                    **inv,
                    'months_pending':      months_pend,
                    'last_checked_period': cf_period,
                })

            carry_forward_rows.append(cf_row)

        # Add new Missing in IMS from this run into pending for next period
        new_missing = results_df[results_df['Status'] == 'Missing in IMS']
        new_pending = []
        for _, mrow in new_missing.iterrows():
            new_pending.append({
                'invoice_no':          str(mrow['Invoice_No']),
                'vendor_name':         str(mrow['Vendor_Name']),
                'vendor_gstin':        str(mrow.get('Books_GSTIN', '')),
                'books_amount':        float(mrow.get('Books_Amount', 0) or 0),
                'books_cgst':          float(mrow.get('Books_CGST',   0) or 0),
                'books_sgst':          float(mrow.get('Books_SGST',   0) or 0),
                'books_igst':          float(mrow.get('Books_IGST',   0) or 0),
                'books_date':          str(mrow.get('Books_Date', '')),
                'itc_at_risk':         float(
                    (mrow.get('Books_CGST', 0) or 0) +
                    (mrow.get('Books_SGST', 0) or 0) +
                    (mrow.get('Books_IGST', 0) or 0)
                ),
                'first_missing_period': cf_period,
                'months_pending':       1,
                'last_checked_period':  cf_period,
            })

        # Persist: still unresolved from prior + newly missing this period
        if cf_gstin:
            save_pending_invoices(cf_gstin, still_pending + new_pending)

        # Merge carry-forward rows into results
        # Exclude any carry-forward invoice that already appears in this run's
        # main results to prevent duplication in the output.
        if carry_forward_rows:
            current_invoices = set(
                str(r.get('Invoice_No', '')).strip().upper()
                for r in results_df.to_dict('records')
                if r.get('Source') in ('Books', 'IMS')
            )
            cf_rows_deduped = [
                r for r in carry_forward_rows
                if str(r.get('Invoice_No', '')).strip().upper() not in current_invoices
            ]
            if cf_rows_deduped:
                cf_df = pd.DataFrame(cf_rows_deduped)
                for col in results_df.columns:
                    if col not in cf_df.columns:
                        cf_df[col] = None
                results_df = pd.concat([results_df, cf_df], ignore_index=True)

        # Carry-forward summary stats
        summary['carry_forward_total']         = len(carry_forward_rows)
        summary['carry_forward_now_filed']     = sum(1 for r in carry_forward_rows if r['Status'] == 'Carry Forward — Now Filed')
        summary['carry_forward_still_pending'] = sum(1 for r in carry_forward_rows if r['Status'] == 'Carry Forward — Still Pending')
        summary['carry_forward_itc_pending']   = round(sum(
            float(r.get('Books_CGST', 0) or 0) +
            float(r.get('Books_SGST', 0) or 0) +
            float(r.get('Books_IGST', 0) or 0)
            for r in carry_forward_rows
            if r['Status'] == 'Carry Forward — Still Pending'
        ), 2)

    except Exception as _cf_err:
        logger.warning(f"Carry-forward check failed (non-fatal): {_cf_err}")
        summary['carry_forward_total']         = 0
        summary['carry_forward_now_filed']     = 0
        summary['carry_forward_still_pending'] = 0
        summary['carry_forward_itc_pending']   = 0
    # ── End Carry-Forward ────────────────────────────────────────────────────
    summary['ims_total_records'] = len(ims_df)

    # ── Cancelled Invoice Detection ──────────────────────────────────────────────
    # Detect invoice + credit note pairs of equal value from the same vendor.
    # These invoices are effectively void — ITC must NOT be claimed on them.
    try:
        cn_df_for_cancel = ims_metadata.get('cn_df', pd.DataFrame()) if ims_metadata else pd.DataFrame()
        cancelled_pairs_df, cancelled_inv_nos = detect_cancelled_invoices(
            results_df, cn_df_for_cancel
        )
        if cancelled_inv_nos:
            # Mark cancelled invoices in main results_df so they show as Cancelled
            def _mark_cancelled(row):
                if (str(row.get('Invoice_No','')).strip().upper() in cancelled_inv_nos
                        and row.get('Source') == 'Books'):
                    return 'Cancelled — Credit Note Issued'
                return row.get('Status', '')
            results_df['Status'] = results_df.apply(_mark_cancelled, axis=1)
            results_df.loc[
                results_df['Status'] == 'Cancelled — Credit Note Issued',
                'CA_Action'
            ] = 'Do NOT claim ITC — invoice fully cancelled by vendor credit note'

        summary['cancelled_pairs_df']    = cancelled_pairs_df
        summary['cancelled_count']        = len(cancelled_pairs_df)
        summary['cancelled_taxable_value'] = round(
            float(cancelled_pairs_df['Taxable_Value'].sum()) if not cancelled_pairs_df.empty else 0, 2
        )
        summary['cancelled_gst_value']    = round(
            float(cancelled_pairs_df['Total_GST'].sum()) if not cancelled_pairs_df.empty else 0, 2
        )
        logger.info(f"Cancelled invoices detected: {len(cancelled_pairs_df)} pairs")
    except Exception as _cx_err:
        logger.warning(f"Cancelled invoice detection failed (non-fatal): {_cx_err}")
        summary['cancelled_pairs_df']    = pd.DataFrame()
        summary['cancelled_count']        = 0
        summary['cancelled_taxable_value'] = 0.0
        summary['cancelled_gst_value']    = 0.0

    # ✅ Explicit metadata binding (bulletproof)
    summary['gstin'] = ims_metadata.get('gstin') if ims_metadata else None
    summary['return_period'] = ims_metadata.get('return_period') if ims_metadata else None
    summary['generated_on'] = ims_metadata.get('generated_on') if ims_metadata else None
    
    logger.info(f"FINAL SUMMARY METADATA → GSTIN={summary.get('gstin')}, PERIOD={summary.get('return_period')}, GENERATED={summary.get('generated_on')}")

    # Build vendor summary
    cn_df = ims_metadata.get('cn_df', pd.DataFrame()) if ims_metadata else pd.DataFrame()
    dn_df = ims_metadata.get('dn_df', pd.DataFrame()) if ims_metadata else pd.DataFrame()
    summary['vendor_summary'] = build_vendor_summary(results_df, ims_df, cn_df, dn_df)

    return results_df, summary


def _derive_gst_rate(cgst: float, sgst: float, igst: float, taxable: float) -> str:
    """
    Derive the GST rate slab (5%, 12%, 18%, 28%, 0%) from tax amounts.
    Works for both IGST (single-leg) and CGST+SGST (split) scenarios.
    Returns a display string like "18%" or "—" if indeterminate.
    """
    try:
        if taxable is None or float(taxable) <= 0:
            return "0%"
        base = float(taxable)
        cgst, sgst, igst = float(cgst or 0), float(sgst or 0), float(igst or 0)
        total_gst = cgst + sgst + igst
        if total_gst <= 0:
            return "0%"
        # Use IGST directly if present, else double CGST (CGST = half of total GST)
        if igst > 0:
            raw_rate = (igst / base) * 100
        else:
            raw_rate = ((cgst + sgst) / base) * 100
        # Snap to nearest standard slab
        for slab in (3, 5, 12, 18, 28):
            if abs(raw_rate - slab) <= 1.5:
                return f"{slab}%"
        # Cess / non-standard — round to 1 dp
        return f"{round(raw_rate, 1)}%"
    except Exception:
        return "—"


def evaluate_gst_match(result: Dict) -> Tuple[str, str, str]:
    """
    Evaluate GST component matching.
    Priority: Tax Type Mismatch > GST Amount Mismatch > GST Matched
    
    Returns:
        Tuple of (gst_status, reason, action_required)
    """
    cgst_diff = abs(result['CGST_Diff'])
    sgst_diff = abs(result['SGST_Diff'])
    igst_diff = abs(result['IGST_Diff'])

    books_igst = result['Books_IGST']
    books_cgst = result['Books_CGST']
    books_sgst = result['Books_SGST']
    ims_igst = result['IMS_IGST']
    ims_cgst = result['IMS_CGST']
    ims_sgst = result['IMS_SGST']

    # Check for tax type mismatch (IGST vs CGST+SGST) — highest priority
    books_has_igst = books_igst > GST_TOLERANCE
    books_has_cgst_sgst = (books_cgst > GST_TOLERANCE) or (books_sgst > GST_TOLERANCE)
    ims_has_igst = ims_igst > GST_TOLERANCE
    ims_has_cgst_sgst = (ims_cgst > GST_TOLERANCE) or (ims_sgst > GST_TOLERANCE)

    if (books_has_igst and ims_has_cgst_sgst) or (books_has_cgst_sgst and ims_has_igst):
        # Calculate what the correct tax should be
        books_total_gst = books_cgst + books_sgst + books_igst
        ims_total_gst = ims_cgst + ims_sgst + ims_igst
        return (
            'Tax Type Mismatch',
            f'Place of Supply mismatch — Books: {"IGST" if books_has_igst else "CGST+SGST"} '
            f'vs Portal: {"IGST" if ims_has_igst else "CGST+SGST"} '
            f'(Total GST Books: ₹{books_total_gst:,.2f} | Portal: ₹{ims_total_gst:,.2f})',
            'Verify Place of Supply with vendor — amend if inter-state vs intra-state is wrong'
        )

    # Check individual GST component amounts
    all_match = (
        cgst_diff <= GST_TOLERANCE and
        sgst_diff <= GST_TOLERANCE and
        igst_diff <= GST_TOLERANCE
    )

    if all_match:
        return ('GST Matched', 'All GST components match within tolerance', 'No action')
    else:
        diffs = []
        if cgst_diff > GST_TOLERANCE:
            diffs.append(f'CGST ₹{result["CGST_Diff"]:+.2f}')
        if sgst_diff > GST_TOLERANCE:
            diffs.append(f'SGST ₹{result["SGST_Diff"]:+.2f}')
        if igst_diff > GST_TOLERANCE:
            diffs.append(f'IGST ₹{result["IGST_Diff"]:+.2f}')
        return (
            'GST Amount Mismatch',
            f'GST component difference: {", ".join(diffs)}',
            'Request vendor to file amendment (GSTR-1A) or raise with CA'
        )






def detect_cancelled_invoices(
    results_df: pd.DataFrame,
    cn_df: pd.DataFrame,
    amount_tolerance: float = 1.0,
) -> tuple:
    """
    Detect invoice–credit note pairs where a vendor has fully cancelled an invoice
    by raising a credit note of the same taxable value.

    Matching criteria (all must hold):
      1. Same GSTIN (vendor identity)
      2. Credit note taxable value == invoice taxable value (within ±1 INR)
      3. Total GST on credit note == total GST on invoice (within ±1 INR)

    Returns
    -------
    cancelled_pairs_df : pd.DataFrame
        One row per matched pair containing both the invoice and CN details.
        Columns: Invoice_No, Vendor_Name, GSTIN, Invoice_Date, Taxable_Value,
                 CGST, SGST, IGST, Total_GST, CN_No, CN_Date, CN_Taxable_Value,
                 CN_CGST, CN_SGST, CN_IGST, CN_Total_GST, Net_ITC_Impact,
                 CA_Action, Reason
    cancelled_invoice_nos : set
        Set of Invoice_No values that are cancelled — used to exclude them
        from the main reconciliation sheets and mark them in results_df.
    """
    if cn_df is None or cn_df.empty or results_df is None or results_df.empty:
        return pd.DataFrame(), set()

    TOLERANCE = amount_tolerance

    # Work only on Books-sourced rows (invoices your company has in ERP)
    books_rows = results_df[results_df['Source'] == 'Books'].copy()
    if books_rows.empty:
        return pd.DataFrame(), set()

    # Build a lookup: GSTIN -> list of credit note rows
    cn_by_gstin = {}
    for _, cn_row in cn_df.iterrows():
        gstin = str(cn_row.get('GSTIN', '')).strip()
        if not gstin or gstin.lower() in ('nan', 'none', '') or len(gstin) < 15:
            continue
        if gstin not in cn_by_gstin:
            cn_by_gstin[gstin] = []
        cn_by_gstin[gstin].append(cn_row)

    cancelled_pairs = []
    cancelled_invoice_nos = set()
    used_cn_indices = set()   # prevent one CN from matching multiple invoices

    for _, inv_row in books_rows.iterrows():
        gstin = str(inv_row.get('Books_GSTIN', '')).strip()
        if not gstin or gstin not in cn_by_gstin:
            continue

        inv_taxable  = float(inv_row.get('Books_Amount', 0) or 0)
        inv_cgst     = float(inv_row.get('Books_CGST',   0) or 0)
        inv_sgst     = float(inv_row.get('Books_SGST',   0) or 0)
        inv_igst     = float(inv_row.get('Books_IGST',   0) or 0)
        inv_total_gst = inv_cgst + inv_sgst + inv_igst

        if inv_taxable <= 0:
            continue   # zero-value invoice — skip

        # Try to find a matching credit note for this invoice
        matched_cn = None
        matched_cn_idx = None

        for cn_idx, cn_row in enumerate(cn_by_gstin[gstin]):
            if cn_idx in used_cn_indices:
                continue

            cn_taxable   = float(cn_row.get('Taxable_Value', 0) or 0)
            cn_cgst      = float(cn_row.get('CGST', 0) or 0)
            cn_sgst      = float(cn_row.get('SGST', 0) or 0)
            cn_igst      = float(cn_row.get('IGST', 0) or 0)
            cn_total_gst = cn_cgst + cn_sgst + cn_igst

            taxable_match = abs(cn_taxable - inv_taxable) <= TOLERANCE
            gst_match     = abs(cn_total_gst - inv_total_gst) <= TOLERANCE

            if taxable_match and gst_match:
                matched_cn     = cn_row
                matched_cn_idx = cn_idx
                break

        if matched_cn is None:
            continue

        # Mark this CN as used so it can't match another invoice
        used_cn_indices.add(matched_cn_idx)

        inv_no = str(inv_row.get('Invoice_No', ''))
        cancelled_invoice_nos.add(inv_no.strip().upper())

        inv_date  = inv_row.get('Books_Date')
        cn_date   = matched_cn.get('Note_Date')
        net_itc   = 0.0   # invoice GST cancelled by CN — net ITC impact is zero

        # Format dates
        try:
            import pandas as _pd
            inv_date_str = _pd.to_datetime(inv_date, errors='coerce').strftime('%d-%m-%Y') if _pd.notna(inv_date) else '—'
        except Exception:
            inv_date_str = str(inv_date or '—')
        try:
            cn_date_str  = _pd.to_datetime(cn_date, errors='coerce').strftime('%d-%m-%Y') if _pd.notna(cn_date) else '—'
        except Exception:
            cn_date_str  = str(cn_date or '—')

        cancelled_pairs.append({
            # Invoice side
            'Invoice_No':         inv_no,
            'Vendor_Name':        str(inv_row.get('Vendor_Name', '')),
            'GSTIN':              gstin,
            'Invoice_Date':       inv_date_str,
            'Taxable_Value':      round(inv_taxable, 2),
            'CGST':               round(inv_cgst, 2),
            'SGST':               round(inv_sgst, 2),
            'IGST':               round(inv_igst, 2),
            'Total_GST':          round(inv_total_gst, 2),
            # Credit Note side
            'CN_No':              str(matched_cn.get('Note_No', '—')),
            'CN_Date':            cn_date_str,
            'CN_Taxable_Value':   round(float(matched_cn.get('Taxable_Value', 0) or 0), 2),
            'CN_CGST':            round(float(matched_cn.get('CGST', 0) or 0), 2),
            'CN_SGST':            round(float(matched_cn.get('SGST', 0) or 0), 2),
            'CN_IGST':            round(float(matched_cn.get('IGST', 0) or 0), 2),
            'CN_Total_GST':       round(float(matched_cn.get('CGST', 0) or 0) +
                                        float(matched_cn.get('SGST', 0) or 0) +
                                        float(matched_cn.get('IGST', 0) or 0), 2),
            # Impact
            'Net_ITC_Impact':     net_itc,
            'CA_Action':          'Do NOT claim ITC — invoice fully cancelled by credit note',
            'Reason':             (
                f'Invoice ₹{inv_taxable:,.2f} (GST ₹{inv_total_gst:,.2f}) fully offset by '
                f'Credit Note {matched_cn.get("Note_No","—")} of equal value — '
                f'net ITC claimable: ₹0'
            ),
        })

    cancelled_pairs_df = pd.DataFrame(cancelled_pairs) if cancelled_pairs else pd.DataFrame()
    return cancelled_pairs_df, cancelled_invoice_nos

def build_vendor_summary(results_df: pd.DataFrame, ims_df: pd.DataFrame, 
                          cn_df: pd.DataFrame, dn_df: pd.DataFrame) -> pd.DataFrame:
    """
    Build per-vendor summary with filing behavior, credit note patterns, and risk level.
    """
    import re
    STATE_CODES = {
        '01':'Jammu & Kashmir','02':'Himachal Pradesh','03':'Punjab','04':'Chandigarh',
        '05':'Uttarakhand','06':'Haryana','07':'Delhi','08':'Rajasthan','09':'Uttar Pradesh',
        '10':'Bihar','11':'Sikkim','12':'Arunachal Pradesh','13':'Nagaland','14':'Manipur',
        '15':'Mizoram','16':'Tripura','17':'Meghalaya','18':'Assam','19':'West Bengal',
        '20':'Jharkhand','21':'Odisha','22':'Chhattisgarh','23':'Madhya Pradesh',
        '24':'Gujarat','26':'Dadra & NH','27':'Maharashtra','28':'Andhra Pradesh (Old)',
        '29':'Karnataka','30':'Goa','31':'Lakshadweep','32':'Kerala','33':'Tamil Nadu',
        '34':'Puducherry','35':'Andaman & Nicobar','36':'Telangana','37':'Andhra Pradesh',
        '38':'Ladakh','97':'Other Territory','99':'Centre Jurisdiction'
    }

    books_df = results_df[results_df['Source'] == 'Books'].copy()
    vendors = {}

    # Also seed vendors from IMS (for CN/DN matching even if not in Books)
    if not ims_df.empty:
        for _, row in ims_df.iterrows():
            gstin = str(row.get('GSTIN', '')).strip()
            if not gstin or gstin.lower() in ('nan', 'none', '') or len(gstin) < 15:
                continue
            name = str(row.get('Vendor_Name', 'Unknown')).strip()
            state_code = gstin[:2] if len(gstin) >= 2 else ''
            if gstin not in vendors:
                vendors[gstin] = {
                    'Vendor_Name': name, 'GSTIN': gstin,
                    'State': STATE_CODES.get(state_code, state_code),
                    'Total_Invoices': 0, 'Total_Taxable_Value': 0.0, 'Total_GST': 0.0,
                    'Matched': 0, 'Missing_in_IMS': 0, 'Tax_Type_Mismatch': 0,
                    'GST_Amount_Mismatch': 0, 'Date_Difference': 0, 'ITC_at_Risk': 0.0,
                    'Invoice_Dates': [], 'Portal_Dates': [],
                    'Credit_Notes': 0, 'Credit_Note_Value': 0.0,
                    'Debit_Notes': 0, 'Debit_Note_Value': 0.0,
                }

    for _, row in books_df.iterrows():
        gstin = str(row.get('Books_GSTIN', '')).strip()
        if not gstin or gstin.lower() in ('nan', 'none', ''):
            continue
        name = str(row.get('Vendor_Name', 'Unknown')).strip()
        key = gstin

        if key not in vendors:
            state_code = gstin[:2] if len(gstin) >= 2 else ''
            vendors[key] = {
                'Vendor_Name': name,
                'GSTIN': gstin,
                'State': STATE_CODES.get(state_code, state_code),
                'Total_Invoices': 0,
                'Total_Taxable_Value': 0.0,
                'Total_GST': 0.0,
                'Matched': 0,
                'Missing_in_IMS': 0,
                'Tax_Type_Mismatch': 0,
                'GST_Amount_Mismatch': 0,
                'Date_Difference': 0,
                'ITC_at_Risk': 0.0,
                'Invoice_Dates': [],
                'Portal_Dates': [],
                'Credit_Notes': 0,
                'Credit_Note_Value': 0.0,
                'Debit_Notes': 0,
                'Debit_Note_Value': 0.0,
            }

        v = vendors[key]
        v['Total_Invoices'] += 1
        v['Total_Taxable_Value'] += float(row.get('Books_Amount', 0) or 0)
        v['Total_GST'] += float((row.get('Books_CGST', 0) or 0) +
                                 (row.get('Books_SGST', 0) or 0) +
                                 (row.get('Books_IGST', 0) or 0))

        status = str(row.get('Status', ''))
        if status == 'Fully Reconciled':
            v['Matched'] += 1
        elif status == 'Missing in IMS':
            v['Missing_in_IMS'] += 1
            v['ITC_at_Risk'] += float(row.get('Books_CGST', 0) or 0) +                                   float(row.get('Books_SGST', 0) or 0) +                                   float(row.get('Books_IGST', 0) or 0)
        elif status == 'Tax Type Mismatch':
            v['Tax_Type_Mismatch'] += 1
        elif status == 'GST Amount Mismatch':
            v['GST_Amount_Mismatch'] += 1
        elif status == 'Date Difference':
            v['Date_Difference'] += 1

        # Filing delay: invoice date vs portal date
        books_date = row.get('Books_Date')
        ims_date = row.get('IMS_Date')
        if pd.notna(books_date) and pd.notna(ims_date):
            try:
                v['Invoice_Dates'].append(pd.to_datetime(books_date))
                v['Portal_Dates'].append(pd.to_datetime(ims_date))
            except:
                pass

    # Credit Notes per vendor
    if not cn_df.empty and 'GSTIN' in cn_df.columns:
        for _, row in cn_df.iterrows():
            gstin = str(row.get('GSTIN', '')).strip()
            if gstin in vendors:
                vendors[gstin]['Credit_Notes'] += 1
                vendors[gstin]['Credit_Note_Value'] += float(row.get('Taxable_Value', 0) or 0)

    # Debit Notes per vendor
    if not dn_df.empty and 'GSTIN' in dn_df.columns:
        for _, row in dn_df.iterrows():
            gstin = str(row.get('GSTIN', '')).strip()
            if gstin in vendors:
                vendors[gstin]['Debit_Notes'] += 1
                vendors[gstin]['Debit_Note_Value'] += float(row.get('Taxable_Value', 0) or 0)

    # Build final rows
    rows = []
    for gstin, v in vendors.items():
        # Avg filing delay
        delays = []
        for inv_dt, portal_dt in zip(v['Invoice_Dates'], v['Portal_Dates']):
            diff = (portal_dt - inv_dt).days
            if 0 <= diff <= 180:  # ignore negative or absurd values
                delays.append(diff)

        avg_delay = round(sum(delays) / len(delays)) if delays else None
        if avg_delay is None:
            filing_delay = 'N/A'
            # QRMP inference: if vendor has invoices in Books but 0 portal matches
            # and invoice date is within last 90 days, likely QRMP filer
            if v['Total_Invoices'] > 0 and v['Matched'] == 0 and v['Missing_in_IMS'] > 0:
                filing_pattern = '⚠ Possible QRMP — check next quarter'
            else:
                filing_pattern = 'Unknown'
        elif avg_delay <= 11:
            filing_delay = f'{avg_delay} days'
            filing_pattern = '✅ Timely'
        elif avg_delay <= 30:
            filing_delay = f'{avg_delay} days'
            filing_pattern = 'Monthly (slight delay)'
        elif avg_delay <= 100:
            filing_delay = f'{avg_delay} days'
            filing_pattern = '⚠ Quarterly (QRMP)'
        else:
            filing_delay = f'{avg_delay} days'
            filing_pattern = '🔴 Delayed / Irregular'

        # Reversal rate
        total_inv = v['Total_Invoices']
        cn_count = v['Credit_Notes']
        reversal_rate = round((cn_count / total_inv) * 100) if total_inv > 0 else 0

        # Risk level
        issues = v['Missing_in_IMS'] + v['Tax_Type_Mismatch'] + v['GST_Amount_Mismatch']
        if issues == 0 and reversal_rate < 20:
            risk = '🟢 Low'
        elif issues <= 1 or (20 <= reversal_rate < 50):
            risk = '🟡 Medium'
        else:
            risk = '🔴 High'

        # Auto notes
        notes = []
        if '⚠ Possible QRMP' in filing_pattern:
            notes.append(f"{v['Missing_in_IMS']} invoice(s) missing — likely QRMP filer, check next quarter's GSTR-2B")
        elif v['Missing_in_IMS'] > 0:
            notes.append(f"{v['Missing_in_IMS']} invoice(s) not filed on portal — follow up with vendor")
        if v['Tax_Type_Mismatch'] > 0:
            notes.append(f"{v['Tax_Type_Mismatch']} Place of Supply mismatch — verify inter/intra state")
        if '🔴 Delayed' in filing_pattern:
            notes.append(f'Consistently delayed filer — avg {filing_delay} to appear on portal')
        if '⚠ Quarterly' in filing_pattern:
            notes.append(f'QRMP filer — invoices appear quarterly, avg delay {filing_delay}')
        if reversal_rate >= 40:
            notes.append(f'High reversal rate ({reversal_rate}%) — {cn_count} credit note(s) against {total_inv} invoice(s)')
        if cn_count > 0 and reversal_rate < 40:
            notes.append(f'{cn_count} credit note(s) raised — ₹{v["Credit_Note_Value"]:,.2f}')
        if not notes:
            notes.append('No issues found')

        match_rate = round((v['Matched'] / total_inv) * 100) if total_inv > 0 else 0

        # Slim 10-column vendor summary — CA-facing essentials only
        rows.append({
            'Vendor Name':        v['Vendor_Name'],
            'GSTIN':              v['GSTIN'],
            'State':              v['State'],
            'Total Invoices':     total_inv,
            'Match Rate (%)':     match_rate,
            'Missing in IMS':     v['Missing_in_IMS'],
            'GST Mismatch':       v['Tax_Type_Mismatch'] + v['GST_Amount_Mismatch'],
            'ITC at Risk (₹)':   round(v['ITC_at_Risk'], 2),
            'Filing Pattern':     filing_pattern,
            'Risk Level':         risk,
            'Notes':              ' | '.join(notes),
        })

    vendor_df = pd.DataFrame(rows)
    if not vendor_df.empty:
        # Clean nan vendor names
        vendor_df['Vendor Name'] = vendor_df['Vendor Name'].replace('nan', '').replace('None', '')
        vendor_df = vendor_df[vendor_df['Vendor Name'].str.strip() != '']

        # Remove IMS-only ghost vendors (0 invoices, 0 notes)
        _has_inv = vendor_df.get('Total Invoices', 0) > 0 if 'Total Invoices' in vendor_df.columns else False
        vendor_df = vendor_df[_has_inv]

        # Sort by risk — High first, then by ITC at Risk descending
        risk_order = {'🔴 High': 0, '🟡 Medium': 1, '🟢 Low': 2}
        vendor_df['_risk_sort'] = vendor_df['Risk Level'].map(risk_order).fillna(3)
        vendor_df = vendor_df.sort_values(
            ['_risk_sort', 'ITC at Risk (₹)'], ascending=[True, False]
        ).drop(columns=['_risk_sort'])

    return vendor_df

def calculate_summary(results_df: pd.DataFrame) -> Dict:
    """Calculate summary statistics from reconciliation results."""
    summary = {
        'total_records': len(results_df),
        'books_records': len(results_df[results_df['Source'] == 'Books']),
        'ims_only_records': len(results_df[results_df['Source'] == 'IMS']),
        'status_counts': {},
        'gst_status_counts': {},
        'books_total_value': float(results_df['Books_Amount'].sum()),
        'ims_total_value': float(results_df['IMS_Taxable_Value'].sum()),
    }
    
    # Count by status
    status_counts = results_df['Status'].value_counts().to_dict()
    summary['status_counts'] = {
        'Fully Reconciled': status_counts.get('Fully Reconciled', 0),
        'GST Amount Mismatch': status_counts.get('GST Amount Mismatch', 0),
        'Tax Type Mismatch': status_counts.get('Tax Type Mismatch', 0),
        'Missing in IMS': status_counts.get('Missing in IMS', 0),
        'Missing in Books': status_counts.get('Missing in Books', 0),
        'Date Difference': status_counts.get('Date Difference', 0),
        'Non-GST Vendor': status_counts.get('Non-GST Vendor', 0),
        'Out of Period': status_counts.get('Out of Period', 0),
        'Carry Forward — Now Filed': status_counts.get('Carry Forward — Now Filed', 0),
        'Carry Forward — Still Pending': status_counts.get('Carry Forward — Still Pending', 0),
        'Cancelled — Credit Note Issued': status_counts.get('Cancelled — Credit Note Issued', 0),
    }
    
    # Count by GST status
    gst_status_counts = results_df['GST_Status'].value_counts().to_dict()
    summary['gst_status_counts'] = gst_status_counts

    # Calculate values per status
    status_values = {}
    for status in results_df['Status'].unique():
        status_df = results_df[results_df['Status'] == status]
        taxable = float(status_df['Books_Amount'].sum() or status_df['IMS_Taxable_Value'].sum())
        gst = float((status_df['Books_CGST'] + status_df['Books_SGST'] + status_df['Books_IGST']).sum())
        status_values[status] = {'taxable': taxable, 'gst': gst}
    summary['status_values'] = status_values

    return summary