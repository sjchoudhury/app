"""
Books/Purchase Register loader module.
Handles Excel files from ERP systems with flexible column mapping.
"""
import pandas as pd
import logging
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Column synonyms for flexible mapping
COLUMN_SYNONYMS = {
    'bill_number': ['bill_number', 'invoice_no', 'doc_number', 'invoice_number', 'bill_no', 'invoice no', 'document_number', 'voucher_no', 'bill no.', 'bill no', 'bill_id', 'vendor_bill_no'],
    'vendor_name': ['vendor_name', 'supplier_name', 'party_name', 'party', 'supplier', 'vendor', 'name'],
    'date': ['date', 'bill_date', 'invoice_date', 'doc_date', 'document_date', 'voucher_date'],
    'amount_without_tax': ['amount_without_tax', 'taxable_value', 'taxable_amount', 'base_amount', 'net_amount', 'basic_amount'],
    'tax_amount': ['tax_amount', 'gst_amount', 'total_tax', 'tax', 'gst'],
    'invoice_amount': ['invoice_amount', 'total_amount', 'gross_amount', 'bill_amount', 'total', 'amount'],
    'cgst': ['cgst', 'central_tax', 'cgst_amount'],
    'sgst': ['sgst', 'state_tax', 'sgst_amount', 'utgst', 'ut_tax'],
    'igst': ['igst', 'integrated_tax', 'igst_amount'],
    'gstin': ['gstin', 'gst_no', 'gst_number', 'supplier_gstin', 'vendor_gstin', 'gst', 'gst no', 'tax_id', 'vat_number'],
}


def normalize_column_name(col: str) -> str:
    """Normalize column name for matching."""
    return str(col).lower().strip().replace(' ', '_').replace('-', '_')


def find_column_mapping(df: pd.DataFrame) -> Dict[str, str]:
    """
    Find the best column mapping based on synonyms.
    Returns a dict mapping our standard names to actual column names in the dataframe.
    """
    mapping = {}
    df_columns_normalized = {normalize_column_name(c): c for c in df.columns}
    
    for standard_name, synonyms in COLUMN_SYNONYMS.items():
        for synonym in synonyms:
            normalized_synonym = normalize_column_name(synonym)
            if normalized_synonym in df_columns_normalized:
                mapping[standard_name] = df_columns_normalized[normalized_synonym]
                logger.info(f"Mapped '{standard_name}' to column '{df_columns_normalized[normalized_synonym]}'")
                break
    
    return mapping


def _has_swapped_dates(series: pd.Series) -> bool:
    """Check if date series has YYYY-DD-MM format by detecting day values > 12 in month position."""
    try:
        sample = series.dropna().astype(str).head(20)
        for val in sample:
            parts = str(val).replace('/', '-').split('-')
            if len(parts) == 3:
                # For YYYY-DD-MM, middle part would be day (>12 means definitely day not month)
                if int(parts[1]) > 12:
                    return True
    except:
        pass
    return False


def load_books_file(file_path: str) -> Tuple[pd.DataFrame, List[str]]:
    """
    Load and parse a Books/Purchase Register Excel file.
    
    Args:
        file_path: Path to the Excel file
        
    Returns:
        Tuple of (processed DataFrame, list of warnings/info messages)
    """
    messages = []
    
    try:
        # Read Excel with header on row 2 (index 1) - company title on row 1
        # Auto-detect header row by scanning first 10 rows
        raw = pd.read_excel(file_path, header=None)
        header_row = 0
        for i in range(10):
            row_vals = [str(v).strip() for v in raw.iloc[i].dropna().values]
            # Header row must have many columns (>=5) AND contain invoice/bill keywords
            if len(row_vals) >= 5:
                row_str = ' '.join(row_vals).lower()
                if any(kw in row_str for kw in [
                    'bill no', 'invoice no', 'invoice_no', 'bill_no', 'voucher no',
                    'bill_number', 'bill_id', 'invoice_number', 'doc_number', 'voucher_number'
                ]):
                    header_row = i
                    break
        # Reset stream position if BytesIO
        if hasattr(file_path, 'seek'):
            file_path.seek(0)
        df = pd.read_excel(file_path, header=header_row)
        messages.append(f"Loaded Excel file with {len(df)} rows")
        
        # Strip column names
        df.columns = [str(c).strip() for c in df.columns]
        
        # Log detected columns
        logger.info(f"Detected columns: {list(df.columns)}")
        messages.append(f"Detected columns: {', '.join(df.columns[:10])}...")
        
        # Find column mapping
        mapping = find_column_mapping(df)
        messages.append(f"Mapped columns: {list(mapping.keys())}")
        
        # Create standardized DataFrame
        result = pd.DataFrame()
        
        # Bill Number (required)
        if 'bill_number' in mapping:
            result['Invoice_No'] = df[mapping['bill_number']].astype(str).str.strip()
        else:
            raise ValueError("Could not find invoice/bill number column")
        
        # Vendor Name
        if 'vendor_name' in mapping:
            result['Vendor_Name'] = df[mapping['vendor_name']].astype(str).str.strip()
        else:
            result['Vendor_Name'] = 'Unknown'
            messages.append("Warning: No vendor name column found")
        
        # Date - handle both YYYY-MM-DD and YYYY-DD-MM (Zoho export quirk)
        if 'date' in mapping:
            raw_dates = df[mapping['date']]

            # Detect date format from first valid sample
            sample = raw_dates.dropna().astype(str).head(5).tolist()
            use_dayfirst = False
            for val in sample:
                parts = str(val).replace('/', '-').split('-')
                if len(parts) == 3:
                    try:
                        # If first part <= 12 and last part is 4-digit year: ambiguous
                        # If first part > 12: definitely DD-MM-YYYY
                        # If middle part > 12: YYYY-DD-MM (Zoho quirk)
                        first, mid, last = int(parts[0]), int(parts[1]), int(parts[2])
                        if last >= 2000:
                            # Format is DD-MM-YYYY or MM-DD-YYYY
                            # Day > 12 confirms DD-MM-YYYY
                            if first > 12:
                                use_dayfirst = True
                            else:
                                # Both could be valid â assume DD-MM-YYYY for Indian ERPs
                                use_dayfirst = True
                        elif first >= 2000:
                            # YYYY-MM-DD or YYYY-DD-MM
                            use_dayfirst = mid > 12  # middle > 12 means it's day
                        break
                    except:
                        pass

            parsed = pd.to_datetime(raw_dates, dayfirst=use_dayfirst, errors='coerce')
            result['Date'] = parsed
            messages.append(f"Parsed {parsed.notna().sum()} valid dates (dayfirst={use_dayfirst})")
        else:
            result['Date'] = pd.NaT
            messages.append("Warning: No date column found")
        
        # GSTIN
        if 'gstin' in mapping:
            result['GSTIN'] = df[mapping['gstin']].astype(str).str.strip()
        else:
            result['GSTIN'] = ''

        # Validate GSTIN format and flag Non-GST vendors
        import re
        gstin_pattern = re.compile(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$')

        def is_valid_gstin(gstin):
            gstin = str(gstin).strip()
            if not gstin or gstin.lower() in ['nan', 'none', '', '-', 'n/a']:
                return False
            return bool(gstin_pattern.match(gstin.upper().strip()))

        result['Is_GST_Vendor'] = result['GSTIN'].apply(is_valid_gstin)
        messages.append(f"GST Vendors: {result['Is_GST_Vendor'].sum()}, Non-GST Vendors: {(~result['Is_GST_Vendor']).sum()}")
        
        # GST Components
        result['CGST'] = pd.to_numeric(df[mapping['cgst']], errors='coerce').fillna(0) if 'cgst' in mapping else 0
        result['SGST'] = pd.to_numeric(df[mapping['sgst']], errors='coerce').fillna(0) if 'sgst' in mapping else 0
        result['IGST'] = pd.to_numeric(df[mapping['igst']], errors='coerce').fillna(0) if 'igst' in mapping else 0
        
        # Calculate Invoice Amount
        if 'invoice_amount' in mapping:
            result['Invoice_Amount'] = pd.to_numeric(df[mapping['invoice_amount']], errors='coerce').fillna(0)
        elif 'amount_without_tax' in mapping:
            base = pd.to_numeric(df[mapping['amount_without_tax']], errors='coerce').fillna(0)
            if 'tax_amount' in mapping:
                tax = pd.to_numeric(df[mapping['tax_amount']], errors='coerce').fillna(0)
            else:
                tax = 0
                logger.warning("tax_amount column not found - using 0 for tax")
            result['Invoice_Amount'] = base + tax
            messages.append("Calculated Invoice Amount from base + tax")
        else:
            result['Invoice_Amount'] = 0
            messages.append("Warning: No amount column found")
        
        # Taxable Value (for comparison with IMS)
        if 'amount_without_tax' in mapping:
            result['Taxable_Value'] = pd.to_numeric(df[mapping['amount_without_tax']], errors='coerce').fillna(0)
        else:
            # Derive from total - tax
            result['Taxable_Value'] = result['Invoice_Amount'] - result['CGST'] - result['SGST'] - result['IGST']
        
        result['Source'] = 'Books'
        
        # Remove rows with empty invoice numbers
        result = result[result['Invoice_No'].str.len() > 0]
        result = result[~result['Invoice_No'].str.lower().isin(['nan', 'none', ''])]
        
        messages.append(f"Processed {len(result)} valid invoice records")
        
        return result, messages
        
    except Exception as e:
        logger.error(f"Error loading books file: {str(e)}")
        raise ValueError(f"Failed to load Books file: {str(e)}")


def load_books_from_bytes(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str]]:
    """Load books file from bytes."""
    import io
    return load_books_file(io.BytesIO(file_bytes))