"""
GST IMS (Invoice Management System) data loader module.
Handles both CSV and Excel files from the GST portal.
"""
import pandas as pd
import logging
from typing import Dict, List, Optional, Tuple
import io

logger = logging.getLogger(__name__)

# GST Portal column mapping
IMS_COLUMN_MAPPING = {
    'Invoice Number': 'Invoice_No',
    'Invoice No': 'Invoice_No',
    'Invoice No.': 'Invoice_No',
    'Inv No': 'Invoice_No',
    'Taxable Value': 'Taxable_Value',
    'Taxable Amount': 'Taxable_Value',
    'Taxable Value (₹)': 'Taxable_Value',
    'Taxable value': 'Taxable_Value',
    'Integrated Tax': 'IGST',
    'Integrated Tax(₹)': 'IGST',
    'IGST': 'IGST',
    'Central Tax': 'CGST',
    'Central Tax(₹)': 'CGST',
    'CGST': 'CGST',
    'State/UT Tax': 'SGST',
    'State/UT Tax(₹)': 'SGST',
    'SGST': 'SGST',
    'UTGST': 'SGST',
    'GSTIN of Supplier': 'GSTIN',
    'Supplier GSTIN': 'GSTIN',
    'GSTIN': 'GSTIN',
    'Trade/Legal Name': 'Vendor_Name',
    'Trade Name': 'Vendor_Name',
    'Legal Name': 'Vendor_Name',
    'Supplier Name': 'Vendor_Name',
    'Invoice Date': 'Date',
    'Invoice Dt': 'Date',
    'Inv Date': 'Date',
    'Date': 'Date',
    'Status': 'IMS_Action_Status',
    'Action Status': 'IMS_Action_Status',
}

# Columns that indicate this is a valid IMS sheet
GST_INDICATOR_COLUMNS = [
    'gstin', 'gst', 'taxable', 'cgst', 'sgst', 'igst', 'invoice', 
    'integrated tax', 'central tax', 'state/ut tax', 'supplier'
]


def score_sheet_validity(df: pd.DataFrame) -> int:
    """Score how likely a sheet contains valid IMS data."""
    score = 0
    columns_lower = [str(c).lower().strip() for c in df.columns]
    
    for indicator in GST_INDICATOR_COLUMNS:
        for col in columns_lower:
            if indicator in col:
                score += 1
                break
    
    return score


def normalize_column_name(col: str) -> str:
    """Clean column name by stripping trailing spaces."""
    return str(col).strip()


def map_ims_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Map IMS columns to standard names."""
    # First, strip trailing spaces from all column names
    df.columns = [normalize_column_name(c) for c in df.columns]
    
    # Create mapping
    rename_map = {}
    for orig_col, standard_col in IMS_COLUMN_MAPPING.items():
        for df_col in df.columns:
            if df_col.lower() == orig_col.lower():
                rename_map[df_col] = standard_col
                break
    
    logger.info(f"IMS column mapping: {rename_map}")
    
    return df.rename(columns=rename_map)


def load_ims_csv(file_bytes: bytes) -> Tuple[pd.DataFrame, List[str]]:
    """Load IMS data from CSV file."""
    messages = []
    
    try:
        # GST portal CSV typically has header rows to skip
        content = file_bytes.decode('utf-8', errors='ignore')
        df = pd.read_csv(
            io.StringIO(content),
            skiprows=2,
            engine='python',
            on_bad_lines='skip'
        )
        messages.append(f"Loaded CSV with {len(df)} rows")
        
    except Exception as e:
        # Try without skiprows
        logger.warning(f"Failed with skiprows=2, trying without: {e}")
        content = file_bytes.decode('utf-8', errors='ignore')
        df = pd.read_csv(
            io.StringIO(content),
            engine='python',
            on_bad_lines='skip'
        )
        messages.append(f"Loaded CSV (no skip) with {len(df)} rows")
    
    return df, messages


def load_ims_excel(file_bytes: bytes) -> Tuple[pd.DataFrame, List[str]]:
    """Load IMS data from Excel file, auto-detecting valid sheets."""
    messages = []
    
    excel_file = pd.ExcelFile(io.BytesIO(file_bytes))
    sheet_names = excel_file.sheet_names
    messages.append(f"Found sheets: {', '.join(sheet_names)}")
    
    # Priority sheets from GST portal multi-sheet format
    target_sheet = None
    for s in ['B2B', 'b2b']:
        if s in sheet_names:
            target_sheet = s
            break
    
    if not target_sheet:
        best_sheet = None
        best_score = 0
        for sheet_name in sheet_names:
            # Skip all non-B2B sheets — CN, DN, CDNR, amendments, etc.
            SKIP_SHEETS = {
                'summary', 'instructions', 'readme', 'help', 'info', 'all other itc',
                'b2b-cn', 'b2b-dn', 'cdnr', 'cdna', 'cdnur',
                'credit notes', 'debit notes', 'credit note', 'debit note',
                'amendments', 'at', 'exempted', 'hsn', 'docs', 'nil rated',
            }
            if sheet_name.lower().strip() in SKIP_SHEETS:
                continue
            try:
                for header_row in [0, 1, 2, 4, 5]:
                    df = pd.read_excel(excel_file, sheet_name=sheet_name, header=header_row)
                    if len(df) > 0 and len(df.columns) > 3:
                        score = score_sheet_validity(df)
                        if score > best_score:
                            best_score = score
                            best_sheet = sheet_name
            except:
                continue
        target_sheet = best_sheet

    if not target_sheet:
        raise ValueError(f"No valid IMS data sheet found in {sheet_names}")

    messages.append(f"Reading sheet: {target_sheet}")

    # Read raw to detect merged header structure
    raw = pd.read_excel(excel_file, sheet_name=target_sheet, header=None)
    
    header_row1 = None
    header_row2 = None
    for i, row in raw.iterrows():
        row_vals = [str(v).lower().strip() for v in row.values]
        if any('gstin of supplier' in v for v in row_vals):
            header_row1 = i
        if any('invoice number' in v or 'invoice no' in v for v in row_vals):
            header_row2 = i
            break

    if header_row1 is not None and header_row2 is not None and header_row2 > header_row1:
        row1 = raw.iloc[header_row1].tolist()
        row2 = raw.iloc[header_row2].tolist()
        
        # Forward fill row1 for merged cells
        filled_row1 = []
        last = ''
        for v in row1:
            if str(v).strip() not in ['', 'nan', 'None']:
                last = str(v).strip()
            filled_row1.append(last)
        
        # Combine rows
        combined = []
        for r1, r2 in zip(filled_row1, row2):
            r2_str = str(r2).strip()
            if r2_str and r2_str not in ['nan', 'None', '']:
                combined.append(r2_str)
            else:
                combined.append(str(r1).strip())
        
        data = raw.iloc[header_row2 + 1:].copy()
        data.columns = combined
        df = data.reset_index(drop=True)
    else:
        df = pd.read_excel(excel_file, sheet_name=target_sheet, header=header_row1 or 0)

    messages.append(f"Loaded {len(df)} rows from sheet {target_sheet}")
    return df, messages


def process_ims_dataframe(df: pd.DataFrame, messages: List[str]) -> pd.DataFrame:
    """Process and standardize IMS DataFrame."""
    
    # Map columns
    df = map_ims_columns(df)
    
    # Ensure required columns exist
    result = pd.DataFrame()
    
    # Invoice Number
    if 'Invoice_No' in df.columns:
        result['Invoice_No'] = df['Invoice_No'].astype(str).str.strip()
    else:
        raise ValueError("Could not find Invoice Number column in IMS data")
    
    # Vendor/Supplier Name
    if 'Vendor_Name' in df.columns:
        result['Vendor_Name'] = df['Vendor_Name'].astype(str).str.strip()
    else:
        result['Vendor_Name'] = 'Unknown'
        messages.append("Warning: No vendor name column in IMS")
    
    # GSTIN
    if 'GSTIN' in df.columns:
        result['GSTIN'] = df['GSTIN'].astype(str).str.strip()
    else:
        result['GSTIN'] = ''
        messages.append("Warning: No GSTIN column in IMS")

    # IMS Action Status
    if 'IMS_Action_Status' in df.columns:
        result['IMS_Action_Status'] = df['IMS_Action_Status'].astype(str).str.strip()
    else:
        result['IMS_Action_Status'] = 'Unknown'
    
    # Date
    if 'Date' in df.columns:
        result['Date'] = pd.to_datetime(df['Date'], dayfirst=True, errors='coerce')
    else:
        result['Date'] = pd.NaT
        messages.append("Warning: No date column in IMS")
    
    # Taxable Value
    if 'Taxable_Value' in df.columns:
        result['Taxable_Value'] = pd.to_numeric(df['Taxable_Value'], errors='coerce').fillna(0)
    else:
        result['Taxable_Value'] = 0
        messages.append("Warning: No taxable value column in IMS")
    
    # GST Components - default to 0 if not present
    result['CGST'] = pd.to_numeric(df['CGST'], errors='coerce').fillna(0) if 'CGST' in df.columns else 0
    result['SGST'] = pd.to_numeric(df['SGST'], errors='coerce').fillna(0) if 'SGST' in df.columns else 0
    result['IGST'] = pd.to_numeric(df['IGST'], errors='coerce').fillna(0) if 'IGST' in df.columns else 0
    
    result['Source'] = 'IMS'
    
    # Remove invalid rows
    result = result[result['Invoice_No'].str.len() > 0]
    result = result[~result['Invoice_No'].str.lower().isin(['nan', 'none', '', 'total'])]
    
    messages.append(f"Processed {len(result)} valid IMS records")
    
    return result


def extract_gstin_from_ims(df: pd.DataFrame, filename: str = '') -> Optional[str]:
    """Extract company GSTIN from IMS data (buyer's GSTIN)."""
    import re

    # Try extracting from filename first (e.g. IMS_21ABICS2144K1ZG_19022026_1.xlsx)
    if filename:
        match = re.search(r'[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}', filename.upper())
        if match:
            return match.group()

    return None


from datetime import datetime

def extract_ims_metadata(
    ims_df: pd.DataFrame,
    filename: str = ''
) -> Dict[str, str]:
    """
    Extract report-level metadata from IMS data.
    """

    # ── GSTIN (BUYER) ─────────────────────────────
    buyer_gstin = extract_gstin_from_ims(ims_df, filename) or "—"

    # ── Return Period ─────────────────────────────
    return_period = "—"

    if 'Date' in ims_df.columns:
        valid_dates = pd.to_datetime(ims_df['Date'], errors='coerce').dropna()
        if not valid_dates.empty:
            dominant_period = valid_dates.dt.to_period('M').value_counts().idxmax()
            return_period = dominant_period.to_timestamp().strftime('%b %Y')

    # ── Generated Date ────────────────────────────
    generated_on = datetime.now().strftime('%d-%m-%Y')

    return {
        "gstin": buyer_gstin,
        "return_period": return_period,
        "generated_on": generated_on
    }




def load_credit_debit_notes(excel_file, sheet_name: str, note_type: str) -> pd.DataFrame:
    """Load credit notes or debit notes from IMS Excel file."""
    try:
        raw = pd.read_excel(excel_file, sheet_name=sheet_name, header=None)

        # Find GSTIN row (row1) and Note number row (row2)
        header_row1, header_row2 = None, None
        for i, row in raw.iterrows():
            row_vals = [str(v).lower().strip() for v in row.values]
            if any('gstin of supplier' in v for v in row_vals):
                header_row1 = i
            if any('credit note number' in v or 'debit note number' in v for v in row_vals):
                header_row2 = i
                break

        if header_row1 is None or header_row2 is None:
            return pd.DataFrame()

        # Use row2 as primary headers, only fill from row1 for truly blank cells
        row1 = [str(v).strip() for v in raw.iloc[header_row1].values]
        row2 = [str(v).strip() for v in raw.iloc[header_row2].values]

        # Build combined headers — prefer row2, fill from row1 only if row2 is blank
        combined = []
        last_r1 = ''
        for r1, r2 in zip(row1, row2):
            if r1 not in ('', 'nan', 'None'):
                last_r1 = r1
            if r2 not in ('', 'nan', 'None'):
                combined.append(r2)
            else:
                combined.append(last_r1)

        # Make column names unique
        seen = {}
        unique_cols = []
        for col in combined:
            if col in seen:
                seen[col] += 1
                unique_cols.append(f"{col}_{seen[col]}")
            else:
                seen[col] = 0
                unique_cols.append(col)

        data = raw.iloc[header_row2 + 1:].copy()
        data.columns = unique_cols
        df = data.reset_index(drop=True)

        # Extract only needed columns by position keywords
        result = pd.DataFrame()
        for col in df.columns:
            col_lower = col.lower().strip()
            if 'gstin of supplier' in col_lower and 'GSTIN' not in result:
                result['GSTIN'] = df[col]
            elif 'trade/legal name' in col_lower and 'Vendor_Name' not in result:
                result['Vendor_Name'] = df[col]
            elif ('credit note number' in col_lower or 'debit note number' in col_lower) and 'Note_No' not in result:
                result['Note_No'] = df[col]
            elif ('credit note date' in col_lower or 'debit note date' in col_lower) and 'Note_Date' not in result:
                result['Note_Date'] = df[col]
            elif 'taxable value' in col_lower and 'Taxable_Value' not in result:
                result['Taxable_Value'] = pd.to_numeric(df[col], errors='coerce').fillna(0)
            elif col_lower == 'integrated tax(₹)' and 'IGST' not in result:
                result['IGST'] = pd.to_numeric(df[col], errors='coerce').fillna(0)
            elif col_lower == 'central tax(₹)' and 'CGST' not in result:
                result['CGST'] = pd.to_numeric(df[col], errors='coerce').fillna(0)
            elif col_lower in ('state/ut tax(₹)',) and 'SGST' not in result:
                result['SGST'] = pd.to_numeric(df[col], errors='coerce').fillna(0)

        result['Note_Type'] = note_type
        if 'GSTIN' in result.columns:
            result = result[result['GSTIN'].astype(str).str.len() > 5]
            result = result[~result['GSTIN'].astype(str).str.lower().isin(['nan', 'none', ''])]
        return result.reset_index(drop=True)
    except Exception as e:
        logger.warning(f"Could not load {sheet_name}: {e}")
        return pd.DataFrame()

def load_ims_from_bytes(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str], Dict[str, str]]:
    """
    Load IMS file from bytes.
    
    Returns:
        Tuple of (DataFrame, messages, metadata)
    """
    messages = []
    filename_lower = filename.lower()

    if filename_lower.endswith('.csv'):
        df, csv_messages = load_ims_csv(file_bytes)
        messages.extend(csv_messages)
    elif filename_lower.endswith(('.xlsx', '.xls')):
        df, excel_messages = load_ims_excel(file_bytes)
        messages.extend(excel_messages)
    else:
        raise ValueError(f"Unsupported file format: {filename}. Use .csv or .xlsx")

    # Process main B2B DataFrame
    result = process_ims_dataframe(df, messages)

    # Load Credit Notes and Debit Notes if Excel
    cn_df = pd.DataFrame()
    dn_df = pd.DataFrame()
    if filename_lower.endswith(('.xlsx', '.xls')):
        try:
            excel_file = pd.ExcelFile(io.BytesIO(file_bytes))
            # Try multiple possible sheet name variants for CN and DN
            _snames_lower = {s.lower().strip(): s for s in excel_file.sheet_names}
            _cn_variants  = ['b2b-cn', 'credit notes', 'credit note', 'cdnr']
            _dn_variants  = ['b2b-dn', 'debit notes',  'debit note',  'cdna']
            for _v in _cn_variants:
                if _v in _snames_lower:
                    cn_df = load_credit_debit_notes(excel_file, _snames_lower[_v], 'Credit Note')
                    if not cn_df.empty:
                        messages.append(f"Loaded {len(cn_df)} credit notes from '{_snames_lower[_v]}'")
                        break
            for _v in _dn_variants:
                if _v in _snames_lower:
                    dn_df = load_credit_debit_notes(excel_file, _snames_lower[_v], 'Debit Note')
                    if not dn_df.empty:
                        messages.append(f"Loaded {len(dn_df)} debit notes from '{_snames_lower[_v]}'")
                        break
        except Exception as e:
            logger.warning(f"Could not load CN/DN sheets: {e}")

    # Extract metadata
    metadata = extract_ims_metadata(result, filename)
    metadata['cn_df'] = cn_df
    metadata['dn_df'] = dn_df

    return result, messages, metadata
