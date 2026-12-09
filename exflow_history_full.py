# =====================================================
# IMPORTS
# =====================================================

import pandas as pd
import numpy as np
from datetime import datetime
from pathlib import Path
import glob
import os
import re

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


# =====================================================
# SQL IMPORT
# =====================================================

def make_engine(server):
    """Create a SQLAlchemy engine for a Windows-authenticated SQL Server."""
    odbc = f"DRIVER={{SQL Server}};SERVER={server};Trusted_Connection=yes"
    return create_engine(URL.create("mssql+pyodbc", query={"odbc_connect": odbc}))


def chunked(items, size=1000):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def read_sql_in_chunks(base_query_template, values, engine, chunk_size=1000):
    """Run a query containing a {in_clause} placeholder in safe batches."""
    if not values:
        return pd.DataFrame()

    frames = []
    for batch in chunked(values, chunk_size):
        formatted = ",".join(f"'{str(v).replace(chr(39), chr(39) * 2)}'" for v in batch)
        sql = base_query_template.format(in_clause=formatted)
        frames.append(pd.read_sql(sql, engine))

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


# =====================================================
# AUTOFIT EXCEL
# =====================================================

def autofit_workbook(file_path):
    wb = load_workbook(file_path)

    for ws in wb.worksheets:
        for column in ws.columns:
            max_length = 0
            column_letter = get_column_letter(column[0].column)

            for cell in column:
                try:
                    if cell.value is not None:
                        max_length = max(max_length, len(str(cell.value)))
                except Exception:
                    pass

            ws.column_dimensions[column_letter].width = max(max_length + 3, 15)

    wb.save(file_path)


# =====================================================
# FILE DATE HELPER
# =====================================================

def extract_file_date(file_path):
    """Extract YYYYMMDD or YYYY-MM-DD from filename; fall back to file mtime."""
    stem = Path(file_path).stem
    match = re.search(r'(?<!\d)(\d{8})(?!\d)', stem)
    if match:
        try:
            return pd.Timestamp(datetime.strptime(match.group(1), '%Y%m%d')).normalize()
        except ValueError:
            pass

    match_dash = re.search(r'(\d{4}-\d{2}-\d{2})', stem)
    if match_dash:
        try:
            return pd.Timestamp(match_dash.group(1)).normalize()
        except ValueError:
            pass

    return pd.Timestamp(datetime.fromtimestamp(os.path.getmtime(file_path))).normalize()


# =====================================================
# PATHS
# =====================================================

path = r'C:\Users\AndrianLukita\OneDrive - Blackwoods Australia\Shortcuts\Market Vendor Pricing - Documents\ExFlow\\'
daily_folder = path + r'Daily Report\\'
full_history_file = path + r'Exflow_History_Full.xlsx'


# =====================================================
# FIND ALL HISTORICAL DAILY REPORTS (SORTED OLDEST -> NEWEST)
# =====================================================

files = glob.glob(
    os.path.join(daily_folder, 'EXFLOW_INVOICE_WORKFLOW_TOOL_*.xlsb')
)

if len(files) == 0:
    raise Exception('No Daily Report files found.')

files_with_dates = sorted(
    [(extract_file_date(f), f) for f in files],
    key=lambda x: (x[0], os.path.basename(x[1]))
)

print()
print('==========================================')
print(f'TOTAL FILES FOUND: {len(files_with_dates)}')
print('==========================================')


# =====================================================
# LOAD & FILTER ALL HISTORICAL EXFLOW REPORTS
# =====================================================

all_dfs = []

for idx, (file_date, file_path) in enumerate(files_with_dates, start=1):
    print(f"[{idx}/{len(files_with_dates)}] Loading {os.path.basename(file_path)} ({file_date.strftime('%Y-%m-%d')})")

    temp_df = pd.read_excel(
        file_path,
        sheet_name='EXFLOW_INVOICES_ALL',
        engine='pyxlsb',
        header=12
    )

    temp_df = temp_df.loc[
        :,
        ~temp_df.columns.astype(str).str.startswith('Unnamed')
    ]

    if temp_df.empty:
        continue

    # Filter to PRICING
    if 'ESCALATION ACCOUNTABILITY' in temp_df.columns:
        temp_df = temp_df[temp_df['ESCALATION ACCOUNTABILITY'] == 'PRICING']

    # Filter to CURRENT WORK QUEUE
    if 'APPROVER HISTORY' in temp_df.columns:
        temp_df = temp_df[temp_df['APPROVER HISTORY'] == 'EXFTTAAPP*(Current)']

    if 'PART NUMBER' in temp_df.columns:
        temp_df = temp_df[
            ~temp_df['PART NUMBER'].astype(str).str.startswith('B', na=False)
        ]
        temp_df['PART NUMBER'] = temp_df['PART NUMBER'].astype(str).str.zfill(8)

    if temp_df.empty:
        continue

    temp_df['_Snapshot_Date'] = file_date
    temp_df['_Source_File'] = os.path.basename(file_path)

    # Create tracking keys
    temp_df['Tracking Key'] = (
        temp_df['VOUCHER ID'].astype(str)
        + '_'
        + temp_df['PO NUMBER'].astype(str)
        + '_'
        + temp_df['PO LINE NUMBER'].astype(str)
        + '_'
        + temp_df['PART NUMBER'].astype(str)
        + '_'
        + temp_df['VENDOR CODE'].astype(str)
    )

    temp_df['Invoice Key'] = (
        temp_df['VOUCHER ID'].astype(str)
        + '_'
        + temp_df['PO NUMBER'].astype(str)
        + '_'
        + temp_df['TAX INVOICE'].astype(str)
    )

    # Convert dates
    for col in ['CREATION DATE', 'DUE DATE']:
        if col in temp_df.columns:
            temp_df[col] = pd.to_datetime(
                temp_df[col],
                unit='D',
                origin='1899-12-30',
                errors='coerce'
            )

    all_dfs.append(temp_df)

if not all_dfs:
    raise Exception('No matching PRICING rows found across historical files.')

df = pd.concat(all_dfs, ignore_index=True)

print()
print('Total filtered rows across all files:', len(df))


# =====================================================
# IMPORT DELTA COST SECTION
# =====================================================

part_numbers = df['PART NUMBER'].dropna().unique().tolist()
engine_pf = make_engine(r'pfactory\PRICINGFACTORY')

delta_query_template = """
SELECT
      t1.[Record_Date]
      ,t1.[Rank]
      ,t1.[Note_Change]
      ,t1.[Vendor_No]
      ,t1.[VendorName]
      ,t1.[Part_NO]
      ,t1.[Vendor_Part_Num]
      ,t1.[Part_Description]
      ,t1.[PPV_Flag]
      ,t1.[Min_Purch_Qty]
      ,t1.[Standard_Pack_Qty]
      ,t1.[Cost]
      ,t1.[Qty_Break_1]
      ,t1.[Qty_Break_Cost_1]
      ,t1.[Qty_Break_2]
      ,t1.[Qty_Break_Cost_2]
      ,t1.[Qty_Break_3]
      ,t1.[Qty_Break_Cost_3]
      ,t1.[Pricing_UOM]
      ,t1.[Stock_UOM]
      ,t1.[Purch_UOM]
      ,t1.[Pricing_Conv]
      ,t1.[Purch_to_Pricing_Conv]
      ,t1.[Category_Group]
      ,t1.[Category_Name]
      ,CASE
        WHEN LEFT(t1.[Vendor_Part_Num],3) = 'NLA'
            THEN 'NLA'
        WHEN LEFT(t1.[Vendor_Part_Num],3) = 'POA'
            THEN 'POA'
        ELSE 'Active'
        END as Part_Status

  FROM [FlintFox_PF].[dbo].[Delta_Cost_Changes] t1
  WHERE 1=1
    --and t1.[Rank] = '1'
    and t1.Part_NO in ({in_clause})

  ORDER BY
   --Vendor_No
  Record_Date desc
"""

dfc = read_sql_in_chunks(delta_query_template, part_numbers, engine_pf)

df['PO DELIVERY DATE'] = pd.to_datetime(df['PO DELIVERY DATE'], format='%d/%m/%Y', errors='coerce')
dfc['Record_Date'] = pd.to_datetime(dfc['Record_Date'], errors='coerce')

sql_columns = [
    'Cost', 'Record_Date', 'Vendor_No', 'VendorName', 'Vendor_Part_Num', 'Part_Description',
    'Min_Purch_Qty', 'Standard_Pack_Qty', 'Pricing_UOM', 'Stock_UOM',
    'Purch_UOM', 'Pricing_Conv', 'Purch_to_Pricing_Conv', 'Part_Status',
]

dfc_match = (
    dfc[['Part_NO'] + sql_columns]
    .rename(columns={'Part_NO': 'PART NUMBER', 'Cost': 'PPV_cost'})
    .dropna(subset=['Record_Date'])
)

df = pd.merge_asof(
    df.sort_values('PO DELIVERY DATE', kind='mergesort'),
    dfc_match.sort_values('Record_Date', kind='mergesort'),
    left_on='PO DELIVERY DATE',
    right_on='Record_Date',
    by='PART NUMBER',
    direction='backward',
    allow_exact_matches=True,
)

df['PPV_cost'] = df['PPV_cost'].round(2)
df.insert(0, 'Action', '')
df.insert(1, 'Comment', '')
df.insert(2, 'Classification', '')
df.insert(10, 'UNIT COST', df['PO LINE ORDER AMOUNT'] / df['PO LINE RECEIVED QTY'])


# =====================================================
# IMPORT SUPPLIER PORTAL
# =====================================================

vendors = df['VENDOR CODE'].dropna().unique().tolist()
engine_sp = make_engine(r'AUGSPDSQL20\PSFCSQL1601')

portal_query_template = """
--AUGSPDSQL20\\PSFCSQL1601---
SELECT
      a1.[RequestId]
	  ,a2.[IsInternalSubmission]
	  ,a2.VendorCode
	  ,a3.[Description] as 'Request Status'
      ,a1.[WISPartNumber]
      ,a1.[VendorPartNumber]
	  ,a4.[Description] as 'Item Description'
      ,a1.[CurrentPrice] as 'OldPrice'
      ,a1.[ProposedPrice]
	  ,a4.[Invoice_Cost]
	  --,(a1.[ProposedPrice]-a1.[CurrentPrice] )/a1.[CurrentPrice] as 'Difference'
      ,a1.[PurchasingUOM]
      ,a1.[PricingUOM]
	  ,a2.[CreatedDate] as 'Submitted Date'
	  ,a2.[CostEffectiveDate]
	  	  ,a2.[IsPendingOrder]
	  ,a2.[PurchaseOrder]
	  ,a4.[PPV_Flag]
	  ,a5.[FirstName] + ' ' + a5.[LastName] as  'Created by'
	  ,a5.[EmailAddress]
	  ,a5.[IsEnabled]
	  ,a2.[LastModifiedDate]
	  ,a6.[FirstName] + ' ' + a6.[LastName] as  'Last Modified by'


  FROM [SupplierPortalAppProd].[dbo].[RequestDetail] a1

  LEFT JOIN [SupplierPortalAppProd].[dbo].[Request] a2 on a1.RequestId = a2.RequestId
  LEFT JOIN [SupplierPortalAppProd].[dbo].[RequestStatus] a3 on a2.RequestStatusId = a3.RequestStatusId
  LEFT JOIN [SupplierPortalAppProd].[stg].[BulkVendorItemsExport_AU] a4 on a2.[VendorCode] = a4.Vendor_No AND a1.[WISPartNumber] = a4.[WIS_Part_No]
  LEFT JOIN [SupplierPortalAppProd].[dbo].[User] a5 on a2.[CreatedBy] = a5.[UserId]
  LEFT JOIN [SupplierPortalAppProd].[dbo].[User] a6 on a2.[LastModifiedBy] = a6.[UserId]


  WHERE 1=1
	and [WISPartNumber] in ({in_clause})

	ORDER BY
	a2.[RequestId] Desc
"""

dfs = read_sql_in_chunks(portal_query_template, part_numbers, engine_sp)

if not dfs.empty and vendors:
    dfs['VendorCode_clean'] = dfs['VendorCode'].astype(str).str.strip()
    vendors_clean = {str(v).strip() for v in vendors}
    dfs = dfs[dfs['VendorCode_clean'].isin(vendors_clean)].drop(columns=['VendorCode_clean'])

dfs['CostEffectiveDate'] = pd.to_datetime(dfs['CostEffectiveDate'], format='%d/%m/%Y', errors='coerce')
dfs = dfs.rename(columns={'WISPartNumber': 'PART NUMBER'})

df['PART NUMBER'] = df['PART NUMBER'].astype(str).str.strip().str.upper()
dfs['PART NUMBER'] = dfs['PART NUMBER'].astype(str).str.strip().str.upper()

df['VENDOR CODE'] = df['VENDOR CODE'].astype(str).str.strip()
dfs['VendorCode'] = dfs['VendorCode'].astype(str).str.strip()

df['PO DELIVERY DATE'] = pd.to_datetime(df['PO DELIVERY DATE'], errors='coerce').astype('datetime64[ns]')
dfs['CostEffectiveDate'] = pd.to_datetime(dfs['CostEffectiveDate'], errors='coerce').astype('datetime64[ns]')

df = df.sort_values(['PO DELIVERY DATE'], kind='mergesort').reset_index(drop=True)
dfs_sorted = dfs.dropna(subset=['CostEffectiveDate']).sort_values(['CostEffectiveDate'], kind='mergesort').reset_index(drop=True)

df = pd.merge_asof(
    df,
    dfs_sorted,
    left_on='PO DELIVERY DATE',
    right_on='CostEffectiveDate',
    left_by=['PART NUMBER', 'VENDOR CODE'],
    right_by=['PART NUMBER', 'VendorCode'],
    direction='backward',
    allow_exact_matches=False,
)

df_forward = pd.merge_asof(
    df[['PO DELIVERY DATE', 'PART NUMBER', 'VENDOR CODE']].reset_index(),
    dfs_sorted,
    left_on='PO DELIVERY DATE',
    right_on='CostEffectiveDate',
    left_by=['PART NUMBER', 'VENDOR CODE'],
    right_by=['PART NUMBER', 'VendorCode'],
    direction='forward',
    allow_exact_matches=False,
).set_index('index').reindex(df.index)


# =====================================================
# LOGIC FOR ACTION
# =====================================================

# Price & Qty Check
df['Price Match'] = np.where(df['UNIT PRICE'].eq(df['UNIT COST']), 'Yes', 'No')
df['Qty Match'] = np.where(
    df['INVOICE QTY'].eq(df['PO LINE ORDER QTY']),
    'Yes',
    'No'
)

# Price different, Qty same
df['Line Amount Match'] = np.where(
    df['PO LINE ORDER AMOUNT'].round(2).eq(df['LINE AMOUNT'].round(2)), 'Yes', 'No')

df['PO & Stibo Match'] = np.where(
    df['UNIT COST'].round(2).eq(df['PPV_cost']), 'Yes', 'No')

df['Invoice & Stibo Match'] = np.where(
    df['UNIT PRICE'].round(2).eq(df['PPV_cost']), 'Yes', 'No')

df['Cost Ratio'] = (df['UNIT COST'] / df['UNIT PRICE']).round(2)
df['Price UOM Match'] = np.where(
    (df['Cost Ratio'].eq(df['Purch_to_Pricing_Conv'])) |
    (df['Cost Ratio'].eq(1 / df['Purch_to_Pricing_Conv'])),
    'Yes', 'No')

df['Invoice = Stibo'] = np.where(
    df['UNIT PRICE'] == df['PPV_cost'], 'Yes', 'No')

df['Portal Date Difference'] = (
    abs(
        df['PO DELIVERY DATE']
- df['CostEffectiveDate']
    )
).dt.days

df['Pending Update'] = np.where(
    df['ProposedPrice'].eq(df['UNIT PRICE']), 'Yes', 'No')

# Price same, Qty different
df['Qty Ratio'] = df['PO LINE ORDER QTY'] / df['INVOICE QTY']
df['Qty UOM Match'] = np.where(
    (df['Qty Ratio'].eq(df['Purch_to_Pricing_Conv'])) |
    (df['Qty Ratio'].eq(1 / df['Purch_to_Pricing_Conv'])),
    'Yes', 'No')

df['Price Ratio'] = np.where(

    (df['UNIT COST'] > 0)

    &

    (df['UNIT PRICE'] > 0),

    np.maximum(
        df['UNIT COST'],
        df['UNIT PRICE']
    )

    /

    np.minimum(
        df['UNIT COST'],
        df['UNIT PRICE']
    ),

    np.nan

)

df['Conversion Match'] = np.where(

    (
        abs(
            df['Price Ratio']
            -
            df['Purch_to_Pricing_Conv']
        ) <= 0.05
    )

    |

    (
        abs(
            df['Qty Ratio']
            -
            df['Purch_to_Pricing_Conv']
        ) <= 0.05
    ),

    'Yes',

    'No'

)

df['Valid UOM Relationship'] = np.where(

    (
        abs(
            df['Price Ratio']
            -
            df['Qty Ratio']
        ) <= 0.05
    )

    &

    (df['Conversion Match'] == 'Yes'),

    'Yes',

    'No'

)

# Price Quantity UOM Match
df['PriceQtyUOM Match'] = np.where(
    (1 / df['Cost Ratio']).round(1) == df['Qty Ratio'], 'Yes', 'No')


# =====================================================
# CLASSIFICATION HELPERS
# =====================================================

df['Amount Difference'] = abs(
    df['LINE AMOUNT']
    -
    df['PO LINE ORDER AMOUNT']
)

df['Amount Variance %'] = np.where(
    df['PO LINE ORDER AMOUNT'] != 0,

    (
        df['Amount Difference']
        /
        abs(df['PO LINE ORDER AMOUNT'])
    ) * 100,

    0
)

df['Possible UOM Issue'] = np.where(

    (df['Price UOM Match'] == 'Yes')
    |
    (df['Qty UOM Match'] == 'Yes')
    |
    (df['PriceQtyUOM Match'] == 'Yes'),

    'Yes',
    'No'
)

df['Total Amount Calculation Match'] = np.where(

    abs(

        (df['UNIT PRICE'] * df['INVOICE QTY'])

        -

        df['LINE AMOUNT']

    ).round(2)

    <= 0.90,

    'Yes',

    'No'
)


# =====================================================
# CLASSIFICATION ENGINE
# =====================================================

df['Classification'] = ''
df['Comment'] = ''
df['Action'] = ''


# CREDIT INVOICE

credit_mask = (

    (df['Classification'] == '')

    &

    (
        (df['INVOICE QTY'] < 0)

        |

        (df['UNIT PRICE'] < 0)

        |

        (df['LINE AMOUNT'] < 0)
    )

)

df.loc[
    credit_mask,
    'Classification'
] = 'Credit Invoice'

df.loc[
    credit_mask,
    'Comment'
] = 'Credit Invoice'

df.loc[
    credit_mask,
    'Action'
] = 'Reject'

#POA

poa_mask = (

    (df['Classification'] == '')

    &

    (df['Part_Status'] == 'POA')

)

df.loc[
    poa_mask,
    'Classification'
] = 'Product POA'

df.loc[
    poa_mask,
    'Comment'
] = 'Product POA'

df.loc[
    poa_mask,
    'Action'
] = 'Reject'

#NLA

nla_mask = (

    (df['Classification'] == '')

    &

    (df['Part_Status'] == 'NLA')

)

df.loc[
    nla_mask,
    'Classification'
] = 'Product NLA'

df.loc[
    nla_mask,
    'Comment'
] = 'Product NLA'

df.loc[
    nla_mask,
    'Action'
] = 'Reject'

# UOM DIFFERENCE

uom_difference_mask = (

    (df['Classification'] == '')

    &

    (df['Qty Ratio'] != 1)

    &

    (
        df['Amount Difference']

        <=

        np.maximum(
            1,
            abs(df['PO LINE ORDER AMOUNT']) * 0.01
        )
    )

)

df.loc[
    uom_difference_mask,
    'Classification'
] = 'UOM Issue'

df.loc[
    uom_difference_mask,
    'Comment'
] = 'UOM Difference'

df.loc[
    uom_difference_mask,
    'Action'
] = 'Reject'

# UOM PROBLEM

uom_problem_mask = (

    (df['Classification'] == '')

    &

    (df['Qty Ratio'] != 1)

    & 

    (df['Possible UOM Issue'] == 'Yes')
    
    &
    
        (df['Purch_to_Pricing_Conv'] > 1)
)

df.loc[
    uom_problem_mask,
    'Classification'
] = 'UOM Issue'

df.loc[
    uom_problem_mask,
    'Comment'
] = 'UOM Problem'

df.loc[
    uom_problem_mask,
    'Action'
] = 'Reject'

#UOM Problem for Price difference

uom_problem_price_mask = (

    (df['Classification'] == '')

    &

    (df['Purch_to_Pricing_Conv'] > 1)

    &

    (df['Price UOM Match'] == 'Yes')

)

df.loc[
    uom_problem_price_mask,
    'Classification'
] = 'UOM Issue'

df.loc[
    uom_problem_price_mask,
    'Comment'
] = 'Price UOM Problem'

df.loc[
    uom_problem_price_mask,
    'Action'
] = 'Reject'

# Quantity Mismatch

quantity_mask = (

    (df['Classification'] == '')

    &

    (df['Qty Match'] == 'No')

)

df.loc[
    quantity_mask,
    'Classification'
] = 'Quantity Mismatch'

df.loc[
    quantity_mask,
    'Comment'
] = 'Quantity Mismatch'

df.loc[
    quantity_mask,
    'Action'
] = 'Reject'

# Approved Price Change

approved_price_mask = (

    (df['Classification'] == '')

    &

    (df['Request Status'].astype(str).str.upper().str.contains('APPROVED', na=False))

    &

    (abs(df['ProposedPrice'] - df['UNIT PRICE']) <= 0.01)

     &

    (df['Portal Date Difference'] <= 30)

     &

    (df['OldPrice'].round(4) != df['ProposedPrice'].round(4))

    &

    (df['UNIT COST'].round(2) == df['OldPrice'].round(2))
)

df.loc[
    approved_price_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    approved_price_mask,
    'Comment'
] = 'Approved Price Change'

df.loc[
    approved_price_mask,
    'Action'
] = 'Check Supplier Portal'

#Approved Price UOM Mask

approved_price_uom_mask = (

    (df['Classification'] == '')

    &

    (df['Request Status'].astype(str).str.upper().str.contains('APPROVED', na=False))

    &

    (
        abs((df['ProposedPrice'] * df['Purch_to_Pricing_Conv']) - df['UNIT PRICE']) <= 0.01
    )

     &

    (df['Portal Date Difference'] <= 30)

     &

    (df['OldPrice'].round(4) != df['ProposedPrice'].round(4))

    &

    (df['UNIT COST'].round(2) == df['OldPrice'].round(2))

)


df.loc[
    approved_price_uom_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    approved_price_uom_mask,
    'Comment'
] = 'Approved Price Change'

df.loc[
    approved_price_uom_mask,
    'Action'
] = 'Check Supplier Portal'


# approved_price_forward_mask

approved_price_forward_mask = (

 (df['Classification'] == '')

 &

 (df_forward['Request Status_y'].astype(str).str.upper().str.contains('APPROVED', na=False))

 &

 (
     abs(
         df['PO DELIVERY DATE']
         -
         df_forward['CostEffectiveDate_y']
     ).dt.days <= 30
 )

 &

 (df_forward['OldPrice_y'].round(4) != df_forward['ProposedPrice_y'].round(4))

 &

 (abs(df_forward['ProposedPrice_y'] - df['UNIT PRICE']) <= 0.01)

)

df.loc[
    approved_price_forward_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    approved_price_forward_mask,
    'Comment'
] = 'Approved Price Change'

df.loc[
    approved_price_forward_mask,
    'Action'
] = 'Check Supplier Portal'

# approved_price_uom_forward_mask

approved_price_uom_forward_mask = (

 (df['Classification'] == '')

 &

 (df_forward['Request Status_y'].astype(str).str.upper().str.contains('APPROVED', na=False))

 &

 (
     abs(
         df['PO DELIVERY DATE']
         -
         df_forward['CostEffectiveDate_y']
     ).dt.days <= 30
 )

 &

 (df_forward['OldPrice_y'].round(4) != df_forward['ProposedPrice_y'].round(4))

 &

 (
    abs((df_forward['ProposedPrice_y'] * df['Purch_to_Pricing_Conv']) - df['UNIT PRICE']) <= 0.01
 )
)


df.loc[
    approved_price_uom_forward_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    approved_price_uom_forward_mask,
    'Comment'
] = 'Approved Price Change'

df.loc[
    approved_price_uom_forward_mask,
    'Action'
] = 'Check Supplier Portal'

# Pending Supplier Portal Request 

pending_request_mask = (

    (df['Classification'] == '')

    &

    (df['Pending Update'] == 'Yes')

    &

    (df['Request Status'].astype(str).str.upper().str.contains('PENDING', na=False))

)

df.loc[
    pending_request_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    pending_request_mask,
    'Comment'
] = 'Pending Supplier Portal Request'

df.loc[
    pending_request_mask,
    'Action'
] = 'Ask Category'



#Vendor uom higher mask


df['Invoice Price Pricing UOM'] = np.where(

    df['Purch_to_Pricing_Conv'] != 1,

    df['UNIT PRICE'] / df['Purch_to_Pricing_Conv'],

    df['UNIT PRICE']

)

vendor_higher_uom_mask = (

    (df['Classification'] == '')

    &

    (df['Purch_to_Pricing_Conv'] != 1)

    &

    (
        df['Invoice Price Pricing UOM']
        >
        df['PPV_cost']
    )

)

df.loc[
    vendor_higher_uom_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    vendor_higher_uom_mask,
    'Comment'
] = 'Vendor Charged Higher'

df.loc[
    vendor_higher_uom_mask,
    'Action'
] = 'Reject'



# Vendor lower uom mask

vendor_lower_uom_mask = (

    (df['Classification'] == '')

    &

    (df['Purch_to_Pricing_Conv'] != 1)

    &

    (
        df['Invoice Price Pricing UOM']
        <
        df['PPV_cost']
    )

)

df.loc[
    vendor_lower_uom_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    vendor_lower_uom_mask,
    'Comment'
] = 'Vendor Charged Lower'

df.loc[
    vendor_lower_uom_mask,
    'Action'
] = 'Reject'






# Vendor charged higher

vendor_higher_mask = (

    (df['Classification'] == '')

    &

    (df['UNIT PRICE'] > df['PPV_cost'])

)

df.loc[
    vendor_higher_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    vendor_higher_mask,
    'Comment'
] = 'Vendor Charged Higher'

df.loc[
    vendor_higher_mask,
    'Action'
] = 'Reject'

# vendor charged lower 

vendor_lower_mask = (

    (df['Classification'] == '')

    &

    (df['UNIT PRICE'] < df['PPV_cost'])

)

df.loc[
    vendor_lower_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    vendor_lower_mask,
    'Comment'
] = 'Vendor Charged Lower'

df.loc[
    vendor_lower_mask,
    'Action'
] = 'Reject'


# TOTAL AMOUNT MISMATCH

amount_calc_mask = (

    (df['Classification'] == '')

    &

    (df['Qty Match'] == 'Yes')

    &

    (df['Total Amount Calculation Match'] == 'No')

)

df.loc[
    amount_calc_mask,
    'Classification'
] = 'Total Amount Calculation Mismatch'

df.loc[
    amount_calc_mask,
    'Comment'
] = 'Total Amount Calculation Mismatch'

df.loc[
    amount_calc_mask,
    'Action'
] = 'Reject'

#OCR PROBLEM

ocr_mask = (

    (df['Classification'] == '')

    &

    (
        (df['UNIT PRICE'] == 0)

        |

        (df['LINE AMOUNT'] == 0)
    )

)

df.loc[
    ocr_mask,
    'Classification'
] = 'Possible OCR Problem'

df.loc[
    ocr_mask,
    'Comment'
] = 'Possible OCR Problem'

df.loc[
    ocr_mask,
    'Action'
] = 'Reject'



# any other non categorized

uncategorised_mask = (
    df['Classification'] == ''
)

df.loc[
    uncategorised_mask,
    'Classification'
] = 'Supplier Price Variance'

df.loc[
    uncategorised_mask,
    'Comment'
] = 'Review Required'

df.loc[
    uncategorised_mask,
    'Action'
] = 'Reject'

print()
print("====================================")
print("Classification Summary")
print("====================================")
print(df["Classification"].value_counts(dropna=False))


# =====================================================
# BUILD FULL HISTORY TABLE (NO DAYS ACTIVE / STATUS / BOUNCE COUNT)
# =====================================================

history_columns = [
    'Classification',
    'Tracking Key',
    'Invoice Key',
    'VOUCHER ID',
    'PO NUMBER',
    'PO LINE NUMBER',
    'PART NUMBER',
    'VENDOR CODE',
    'VENDOR NAME',
    'MATCHING COMMENT',
    '_Snapshot_Date',
    'DUE DATE',
    'INVOICE QTY',
    'UNIT PRICE',
    'LINE AMOUNT',
    'PO UNIT COST',
    'PO LINE RECEIVED QTY',
    'PO LINE ORDER AMOUNT',
    'PO LINE ORDER QTY'
]

ordered_df = df[history_columns].sort_values('_Snapshot_Date', kind='mergesort')

first_seen = ordered_df.groupby('Tracking Key', as_index=False)['_Snapshot_Date'].min().rename(columns={'_Snapshot_Date': 'First Seen'})
last_seen = ordered_df.groupby('Tracking Key', as_index=False)['_Snapshot_Date'].max().rename(columns={'_Snapshot_Date': 'Last Seen'})

latest_rows = (
    ordered_df.drop_duplicates(subset=['Tracking Key'], keep='last')
    .drop(columns=['_Snapshot_Date'])
    .merge(first_seen, on='Tracking Key', how='left')
    .merge(last_seen, on='Tracking Key', how='left')
)

final_history_columns = [
    'Classification',
    'Tracking Key',
    'Invoice Key',
    'VOUCHER ID',
    'PO NUMBER',
    'PO LINE NUMBER',
    'PART NUMBER',
    'VENDOR CODE',
    'VENDOR NAME',
    'MATCHING COMMENT',
    'First Seen',
    'Last Seen',
    'DUE DATE',
    'INVOICE QTY',
    'UNIT PRICE',
    'LINE AMOUNT',
    'PO UNIT COST',
    'PO LINE RECEIVED QTY',
    'PO LINE ORDER AMOUNT',
    'PO LINE ORDER QTY'
]

history_full = latest_rows[final_history_columns].copy()


# =====================================================
# SAVE FULL HISTORY FILE
# =====================================================

with pd.ExcelWriter(full_history_file, engine="openpyxl") as writer:
    history_full.to_excel(
        writer,
        sheet_name="History",
        index=False
    )

autofit_workbook(full_history_file)

print()
print("======================================")
print("Full History Created")
print(f"Unique Tracking Keys: {len(history_full)}")
print(full_history_file)
print("======================================")
