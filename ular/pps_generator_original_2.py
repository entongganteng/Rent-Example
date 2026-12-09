"""
PPS Price Load Template — Dynamics 365 Import Tool
Generates the PPS Excel workbook structure with all revised rules:
- Input rows: Row 16 to Row 200 on 'Input_Workspace'
- Default From Date: 2023-09-01 00:00:00 | Default To Date: 2099-01-31 23:59:59
- Date Format: yyyy-mm-dd hh:mm:ss
- Uses INT(E)+TIME(23,59,59) on LineEffectiveToDate/ToDate so 23:59:59 is never double-added
- Includes VBA Module1 (Clear_Inputs, Refresh_SQL, Export_Dynamics) and Input_Workspace Worksheet_Change event
"""

from datetime import datetime
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation

START_ROW = 16
END_ROW = 200
DEFAULT_FROM_DT = datetime(2023, 9, 1, 0, 0, 0)
DEFAULT_TO_DT = datetime(2099, 1, 31, 23, 59, 59)
DT_FORMAT = "yyyy-mm-dd hh:mm:ss"

VBA_MODULE_1 = r'''Option Explicit

Private Const START_ROW As Long = 16
Private Const END_ROW As Long = 200
Private Const DEFAULT_FROM_DT As String = "2023-09-01 00:00:00"
Private Const DEFAULT_TO_DT As String = "2099-01-31 23:59:59"

Public Sub Clear_Inputs()
    Dim ws As Worksheet
    Dim dtFrom As Date
    Dim dtTo As Date

    On Error GoTo ErrHandler
    Set ws = ThisWorkbook.Sheets("Input_Workspace")
    dtFrom = CDate(DEFAULT_FROM_DT)
    dtTo = CDate(DEFAULT_TO_DT)

    Application.ScreenUpdating = False
    Application.EnableEvents = False

    ws.Range("B" & START_ROW & ":G" & END_ROW).ClearContents
    ws.Range("D" & START_ROW).Value = dtFrom
    ws.Range("E" & START_ROW).Value = dtTo
    ws.Range("D" & START_ROW & ":E" & START_ROW).NumberFormat = "yyyy-mm-dd hh:mm:ss"

    Application.EnableEvents = True
    Application.ScreenUpdating = True
    MsgBox "Inputs cleared from row " & START_ROW & " and default dates set on row " & START_ROW & ".", vbInformation, "PPS Tool"
    Exit Sub

ErrHandler:
    Application.EnableEvents = True
    Application.ScreenUpdating = True
    MsgBox "Error in Clear_Inputs: " & Err.Description, vbCritical, "PPS Tool Error"
End Sub

Public Sub Refresh_SQL()
    Dim ws As Worksheet

    On Error GoTo ErrHandler
    Application.ScreenUpdating = False

    For Each ws In ThisWorkbook.Worksheets
        ws.Calculate
    Next ws

    ThisWorkbook.RefreshAll
    Application.CalculateUntilAsyncQueriesDone
    Application.Calculation = xlCalculationAutomatic

    Application.ScreenUpdating = True
    MsgBox "Database refreshed and line numbers updated.", vbInformation, "PPS Tool"
    Exit Sub

ErrHandler:
    Application.ScreenUpdating = True
    MsgBox "Error in Refresh_SQL: " & Err.Description, vbCritical, "PPS Tool Error"
End Sub

Public Sub Export_Dynamics()
    Dim folderPath As String
    Dim datePrefix As String
    Dim overlapCount As Long
    Dim resp As VbMsgBoxResult
    Dim wsIn As Worksheet
    Dim exportedCount As Long

    On Error GoTo ErrHandler
    Set wsIn = ThisWorkbook.Sheets("Input_Workspace")
    folderPath = ThisWorkbook.Path

    If folderPath = "" Then
        MsgBox "Please save this workbook first so files can be exported to the same folder.", vbExclamation, "PPS Tool"
        Exit Sub
    End If

    ApplyDefaultDatesToActiveRows
    Application.CalculateFullRebuild

    datePrefix = Format(Date, "yyyymmdd")
    overlapCount = Application.WorksheetFunction.CountIf(wsIn.Range("I" & START_ROW & ":I" & END_ROW), "OVERLAP - Running PPS")

    If overlapCount > 0 Then
        resp = MsgBox(overlapCount & " item(s) already have an active running PPS today." & vbCrLf & vbCrLf & _
                      "Click YES to generate 2 files:" & vbCrLf & _
                      "  1) " & datePrefix & "-pps-stop.xlsx (stops active PPS tonight)" & vbCrLf & _
                      "  2) " & datePrefix & "-pps-new.xlsx (starts new PPS from today)" & vbCrLf & vbCrLf & _
                      "Click NO to generate only the new PPS file.", _
                      vbYesNoCancel + vbExclamation, "Active PPS Overlap Detected")

        If resp = vbCancel Then Exit Sub

        If resp = vbYes Then
            exportedCount = ExportNonEmptyRows("Stop_Existing_PPS", folderPath & "\" & datePrefix & "-pps-stop.xlsx")
            exportedCount = exportedCount + ExportNonEmptyRows("New_PPS_Load", folderPath & "\" & datePrefix & "-pps-new.xlsx")
            MsgBox "Exported stop and new PPS files (" & exportedCount & " total rows).", vbInformation, "PPS Tool"
        Else
            exportedCount = ExportNonEmptyRows("New_PPS_Load", folderPath & "\" & datePrefix & "-pps.xlsx")
            MsgBox "Exported new PPS file (" & exportedCount & " rows).", vbInformation, "PPS Tool"
        End If
    Else
        exportedCount = ExportNonEmptyRows("New_PPS_Load", folderPath & "\" & datePrefix & "-pps.xlsx")
        MsgBox "Dynamics PPS export complete (" & exportedCount & " rows)!", vbInformation, "PPS Tool"
    End If
    Exit Sub

ErrHandler:
    Application.EnableEvents = True
    Application.ScreenUpdating = True
    Application.DisplayAlerts = True
    MsgBox "Error in Export_Dynamics: " & Err.Description, vbCritical, "PPS Tool Error"
End Sub

Public Sub ApplyDefaultDatesToActiveRows()
    Dim ws As Worksheet
    Dim r As Long
    Dim dtFrom As Date
    Dim dtTo As Date

    Set ws = ThisWorkbook.Sheets("Input_Workspace")
    dtFrom = CDate(DEFAULT_FROM_DT)
    dtTo = CDate(DEFAULT_TO_DT)

    Application.ScreenUpdating = False
    Application.EnableEvents = False

    For r = START_ROW To END_ROW
        If Application.WorksheetFunction.CountA(ws.Range("B" & r & ":C" & r & ",F" & r & ":G" & r)) > 0 Then
            If IsEmpty(ws.Cells(r, 4).Value) Or Trim(CStr(ws.Cells(r, 4).Value)) = "" Then
                ws.Cells(r, 4).Value = dtFrom
            End If
            If IsEmpty(ws.Cells(r, 5).Value) Or Trim(CStr(ws.Cells(r, 5).Value)) = "" Then
                ws.Cells(r, 5).Value = dtTo
            End If
            ws.Cells(r, 4).NumberFormat = "yyyy-mm-dd hh:mm:ss"
            ws.Cells(r, 5).NumberFormat = "yyyy-mm-dd hh:mm:ss"
        End If
    Next r

    Application.EnableEvents = True
    Application.ScreenUpdating = True
End Sub

Private Function ExportNonEmptyRows(ByVal srcSheetName As String, ByVal outPath As String) As Long
    Dim srcWs As Worksheet
    Dim wbOut As Workbook
    Dim outWs As Worksheet
    Dim lastRow As Long
    Dim r As Long
    Dim outRow As Long

    Set srcWs = ThisWorkbook.Sheets(srcSheetName)
    Set wbOut = Workbooks.Add(xlWBATWorksheet)
    Set outWs = wbOut.Sheets(1)
    outWs.Name = "Trade_agreement_import"

    srcWs.Range("A1:AO1").Copy
    outWs.Range("A1").PasteSpecial xlPasteValues

    outRow = 2
    lastRow = srcWs.Cells(srcWs.Rows.Count, "A").End(xlUp).Row
    If lastRow < 2 Then
        lastRow = srcWs.UsedRange.Row + srcWs.UsedRange.Rows.Count - 1
    End If

    For r = 2 To lastRow
        If Application.WorksheetFunction.CountA(srcWs.Range("A" & r & ":AO" & r)) > 0 Then
            If Trim(CStr(srcWs.Cells(r, 1).Value)) <> "" Then
                srcWs.Range("A" & r & ":AO" & r).Copy
                outWs.Range("A" & outRow).PasteSpecial xlPasteValues
                outRow = outRow + 1
            End If
        End If
    Next r

    If outRow > 2 Then
        outWs.Range("N2:O" & (outRow - 1)).NumberFormat = "yyyy-mm-dd hh:mm:ss"
        outWs.Range("R2:S" & (outRow - 1)).NumberFormat = "yyyy-mm-dd hh:mm:ss"
    End If

    outWs.UsedRange.EntireColumn.AutoFit

    Application.DisplayAlerts = False
    wbOut.SaveAs Filename:=outPath, FileFormat:=51
    wbOut.Close SaveChanges:=False
    Application.DisplayAlerts = True

    ExportNonEmptyRows = outRow - 2
End Function
'''

VBA_SHEET_EVENT = r'''Option Explicit

Private Sub Worksheet_Change(ByVal Target As Range)
    Dim watchRange As Range
    Set watchRange = Me.Range("B16:C200,F16:G200")
    If Application.Intersect(Target, watchRange) Is Nothing Then Exit Sub
    ApplyDefaultDatesToActiveRows
End Sub
'''

DYNAMICS_HEADERS = [
    "TradeAgreementJournalNumber", "LineNumber", "JournalName", "Description",
    "PriceGroupId", "AccountCode", "AccountRelation", "ItemCode", "ItemRelation",
    "ConfigId", "InventSizeId", "InventColorId", "InventStyleId",
    "FromDate", "ToDate", "QuantityAmountFrom", "QuantityAmountTo",
    "LineEffectiveFromDate", "LineEffectiveToDate", "Amount", "Currency",
    "PriceUnit", "UnitId", "PriceCharges", "LeadTime", "WorkingDays",
    "SearchAgain", "FindNext", "DisregardLeadTime", "WillSearchAgain",
    "GenericCurrency", "InventSiteId", "InventLocationId", "WarehouseId",
    "VendorAccount", "AgreementStatus", "SourceSystem", "Notes",
    "CreatedBy", "ModifiedBy", "ExternalReference"
]


def build_workbook(output_path: str = "PPS_Price_Load_Template_Original_v2.xlsx") -> None:
    wb = openpyxl.Workbook()

    ws_in = wb.active
    ws_in.title = "Input_Workspace"
    ws_active = wb.create_sheet("Active_PPS_DB")
    ws_max = wb.create_sheet("MaxLine_DB")
    ws_new = wb.create_sheet("New_PPS_Load")
    ws_stop = wb.create_sheet("Stop_Existing_PPS")
    ws_lookup = wb.create_sheet("LookUp")
    ws_vba = wb.create_sheet("VBA_Code_Reference")

    font_title = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    font_sub = Font(name="Calibri", size=10, italic=True, color="FFFFFF")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_lbl = Font(name="Calibri", size=10, bold=True, color="1E293B")
    font_data = Font(name="Calibri", size=10, color="0F172A")
    font_note = Font(name="Calibri", size=9, color="334155")

    fill_title = PatternFill("solid", fgColor="1F4E78")
    fill_sub = PatternFill("solid", fgColor="2F5597")
    fill_hdr = PatternFill("solid", fgColor="1F4E78")
    fill_ctrl = PatternFill("solid", fgColor="D9E1F2")
    fill_zebra = PatternFill("solid", fgColor="F2F5F9")
    fill_date_def = PatternFill("solid", fgColor="EFF6FF")

    thin = Side(style="thin", color="CBD5E1")
    border_cell = Border(left=thin, right=thin, top=thin, bottom=thin)

    # 1. Input_Workspace
    ws_in.views.sheetView[0].showGridLines = True
    ws_in.merge_cells("B2:N2")
    ws_in["B2"] = "PPS Price Load Template — Dynamics 365 Import Tool"
    ws_in["B2"].font = font_title
    ws_in["B2"].fill = fill_title
    ws_in["B2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_in.row_dimensions[2].height = 28

    ws_in.merge_cells("B3:N3")
    ws_in["B3"] = "Enter rows starting at Row 16 | Dates auto-default to 2023-09-01 00:00:00 and 2099-01-31 23:59:59 (yyyy-mm-dd hh:mm:ss)"
    ws_in["B3"].font = font_sub
    ws_in["B3"].fill = fill_sub
    ws_in["B3"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_in.row_dimensions[3].height = 20

    ws_in["B5"] = "Next Line Number Seed"
    ws_in["B5"].font = font_lbl
    ws_in["B6"] = "=IFERROR(MAX(MaxLine_DB!A2:A5000), 1000)"
    ws_in["B6"].font = font_data
    ws_in["B6"].fill = fill_ctrl
    ws_in["B6"].border = border_cell

    ws_in["D5"] = "Default From Date"
    ws_in["D5"].font = font_lbl
    ws_in["D6"] = DEFAULT_FROM_DT
    ws_in["D6"].number_format = DT_FORMAT
    ws_in["D6"].font = font_data
    ws_in["D6"].fill = fill_ctrl
    ws_in["D6"].border = border_cell

    ws_in["E5"] = "Default To Date"
    ws_in["E5"].font = font_lbl
    ws_in["E6"] = DEFAULT_TO_DT
    ws_in["E6"].number_format = DT_FORMAT
    ws_in["E6"].font = font_data
    ws_in["E6"].fill = fill_ctrl
    ws_in["E6"].border = border_cell

    ws_in["G5"] = "Active Rows Count"
    ws_in["G5"].font = font_lbl
    ws_in["G6"] = f"=COUNTA(B{START_ROW}:B{END_ROW})"
    ws_in["G6"].font = font_data
    ws_in["G6"].fill = fill_ctrl
    ws_in["G6"].border = border_cell

    ws_in["I5"] = "Overlap Rows Detected"
    ws_in["I5"].font = font_lbl
    ws_in["I6"] = f'=COUNTIF(I{START_ROW}:I{END_ROW},"OVERLAP - Running PPS")'
    ws_in["I6"].font = font_data
    ws_in["I6"].fill = fill_ctrl
    ws_in["I6"].border = border_cell

    ws_in.merge_cells("B11:N13")
    ws_in["B11"] = (
        "MACRO BUTTONS (Assign in Excel -> Right-click Button -> Assign Macro):\n"
        "  • Clear Inputs     -> Clear_Inputs      (Clears B16:G200 and sets D16 = 2023-09-01 00:00:00, E16 = 2099-01-31 23:59:59)\n"
        "  • Refresh SQL      -> Refresh_SQL       (Refreshes SQL tables and recalculates line numbers)\n"
        "  • Export Dynamics  -> Export_Dynamics   (Exports YYYYMMDD-pps.xlsx or split -stop / -new files)"
    )
    ws_in["B11"].font = font_note
    ws_in["B11"].fill = fill_ctrl
    ws_in["B11"].alignment = Alignment(wrap_text=True, vertical="center")
    for rr in range(11, 14):
        ws_in.row_dimensions[rr].height = 18

    headers_in = [
        ("B", "Vendor Number"),
        ("C", "BW Part Number"),
        ("D", "PPS Start Date"),
        ("E", "PPS End Date"),
        ("F", "Proposed PPS Price"),
        ("G", "UOM"),
        ("H", "Formatted Part"),
        ("I", "Status / Overlap Check"),
        ("J", "Existing Agreement ID"),
        ("K", "Existing Start Date"),
        ("L", "Existing End Date"),
        ("M", "Existing Price"),
        ("N", "Assigned Line #"),
    ]
    ws_in.row_dimensions[15].height = 24
    for col_let, text in headers_in:
        cell = ws_in[f"{col_let}15"]
        cell.value = text
        cell.font = font_hdr
        cell.fill = fill_hdr
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_cell

    for r in range(START_ROW, END_ROW + 1):
        ws_in.row_dimensions[r].height = 19
        row_fill = fill_zebra if r % 2 == 1 else PatternFill(fill_type=None)

        for col_idx in range(2, 15):
            c = ws_in.cell(r, col_idx)
            c.font = font_data
            c.border = border_cell
            if row_fill.fill_type:
                c.fill = row_fill

        if r == START_ROW:
            ws_in[f"D{r}"] = DEFAULT_FROM_DT
            ws_in[f"E{r}"] = DEFAULT_TO_DT
            ws_in[f"D{r}"].fill = fill_date_def
            ws_in[f"E{r}"].fill = fill_date_def

        ws_in[f"D{r}"].number_format = DT_FORMAT
        ws_in[f"E{r}"].number_format = DT_FORMAT
        ws_in[f"F{r}"].number_format = "#,##0.00"
        ws_in[f"K{r}"].number_format = DT_FORMAT
        ws_in[f"L{r}"].number_format = DT_FORMAT
        ws_in[f"M{r}"].number_format = "#,##0.00"

        ws_in[f"H{r}"] = f'=IF(C{r}="","",TEXT(C{r},"00000000"))'
        ws_in[f"I{r}"] = f'=IF(B{r}="","",IF(J{r}<>"","OVERLAP - Running PPS","NEW LINE"))'
        ws_in[f"J{r}"] = (
            f'=IF(B{r}="","",IFERROR(INDEX(Active_PPS_DB!$F$2:$F$5000,'
            f'MATCH(1,(Active_PPS_DB!$G$2:$G$5000=TEXT(B{r},"0"))*'
            f'(Active_PPS_DB!$I$2:$I$5000=H{r})*'
            f'(Active_PPS_DB!$C$2:$C$5000<=TODAY())*'
            f'((Active_PPS_DB!$B$2:$B$5000>=TODAY())+(Active_PPS_DB!$B$2:$B$5000=DATE(1900,1,1))),0)),""))'
        )
        ws_in[f"K{r}"] = f'=IF(J{r}="","",IFERROR(INDEX(Active_PPS_DB!$C$2:$C$5000,MATCH(J{r},Active_PPS_DB!$F$2:$F$5000,0)),""))'
        ws_in[f"L{r}"] = f'=IF(J{r}="","",IFERROR(INDEX(Active_PPS_DB!$B$2:$B$5000,MATCH(J{r},Active_PPS_DB!$F$2:$F$5000,0)),""))'
        ws_in[f"M{r}"] = f'=IF(J{r}="","",IFERROR(INDEX(Active_PPS_DB!$E$2:$E$5000,MATCH(J{r},Active_PPS_DB!$F$2:$F$5000,0)),""))'
        ws_in[f"N{r}"] = f'=IF(B{r}="","",$B$6+COUNTA($B${START_ROW}:B{r}))'

    ws_in.freeze_panes = "B16"

    dv_uom = DataValidation(type="list", formula1="=LookUp!$A$2:$A$20", allow_blank=True)
    ws_in.add_data_validation(dv_uom)
    dv_uom.add(f"G{START_ROW}:G{END_ROW}")

    # 2. Active_PPS_DB, MaxLine_DB, LookUp
    active_headers = [
        "RecordKey", "ToDate", "FromDate", "Currency", "Price",
        "AgreementId", "VendorAccount", "ItemName", "ItemRelation", "UnitId"
    ]
    for idx, h in enumerate(active_headers, start=1):
        c = ws_active.cell(1, idx, h)
        c.font = font_hdr
        c.fill = fill_hdr
        c.border = border_cell

    ws_max.cell(1, 1, "MaxLineNumber").font = font_hdr
    ws_max.cell(1, 1).fill = fill_hdr
    ws_max.cell(2, 1, 1000)

    ws_lookup.cell(1, 1, "Valid_UOM").font = font_hdr
    ws_lookup.cell(1, 1).fill = fill_hdr
    for idx, uom in enumerate(["EA", "PK", "BX", "CT", "KG", "M", "L", "SET", "PR", "RL"], start=2):
        ws_lookup.cell(idx, 1, uom)

    # 3. New_PPS_Load & Stop_Existing_PPS (Mapped to Input_Workspace Row 16..200)
    for sheet in (ws_new, ws_stop):
        for col_idx, h in enumerate(DYNAMICS_HEADERS, start=1):
            c = sheet.cell(1, col_idx, h)
            c.font = font_hdr
            c.fill = fill_hdr
            c.border = border_cell

    for offset in range(END_ROW - START_ROW + 1):
        in_r = START_ROW + offset
        out_r = 2 + offset

        ws_new[f"A{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","","PPS-LOAD")'
        ws_new[f"B{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",Input_Workspace!N{in_r})'
        ws_new[f"G{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",TEXT(Input_Workspace!B{in_r},"0"))'
        ws_new[f"I{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",Input_Workspace!H{in_r})'
        ws_new[f"N{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",IF(Input_Workspace!I{in_r}="OVERLAP - Running PPS",TODAY(),Input_Workspace!D{in_r}))'
        ws_new[f"O{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",INT(Input_Workspace!E{in_r})+TIME(23,59,59))'
        ws_new[f"R{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",N{out_r})'
        ws_new[f"S{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",O{out_r})'
        ws_new[f"T{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",Input_Workspace!F{in_r})'
        ws_new[f"U{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","","AUD")'
        ws_new[f"W{out_r}"] = f'=IF(Input_Workspace!B{in_r}="","",Input_Workspace!G{in_r})'

        for col_dt in ("N", "O", "R", "S"):
            ws_new[f"{col_dt}{out_r}"].number_format = DT_FORMAT

        ws_stop[f"A{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","","PPS-STOP")'
        ws_stop[f"B{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!N{in_r})'
        ws_stop[f"G{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",TEXT(Input_Workspace!B{in_r},"0"))'
        ws_stop[f"I{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!H{in_r})'
        ws_stop[f"N{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!K{in_r})'
        ws_stop[f"O{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",TODAY()+TIME(23,59,59))'
        ws_stop[f"R{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!K{in_r})'
        ws_stop[f"S{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",TODAY()+TIME(23,59,59))'
        ws_stop[f"T{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!M{in_r})'
        ws_stop[f"U{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","","AUD")'
        ws_stop[f"W{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!G{in_r})'
        ws_stop[f"AO{out_r}"] = f'=IF(Input_Workspace!I{in_r}<>"OVERLAP - Running PPS","",Input_Workspace!J{in_r})'

        for col_dt in ("N", "O", "R", "S"):
            ws_stop[f"{col_dt}{out_r}"].number_format = DT_FORMAT

    # 4. VBA_Code_Reference tab
    ws_vba["A1"] = "Standard Module (Module1) — Paste into Module1 in Alt+F11"
    ws_vba["A1"].font = font_hdr
    ws_vba["A1"].fill = fill_hdr
    ws_vba["A2"] = VBA_MODULE_1
    ws_vba["A2"].alignment = Alignment(wrap_text=True, vertical="top")

    ws_vba["B1"] = "Sheet Event (Input_Workspace) — Right-click Input_Workspace tab -> View Code"
    ws_vba["B1"].font = font_hdr
    ws_vba["B1"].fill = fill_hdr
    ws_vba["B2"] = VBA_SHEET_EVENT
    ws_vba["B2"].alignment = Alignment(wrap_text=True, vertical="top")

    ws_vba.column_dimensions["A"].width = 85
    ws_vba.column_dimensions["B"].width = 65
    ws_vba.row_dimensions[2].height = 600

    col_widths = {
        "A": 4, "B": 16, "C": 16, "D": 22, "E": 22, "F": 18, "G": 10,
        "H": 16, "I": 24, "J": 20, "K": 22, "L": 22, "M": 16, "N": 16
    }
    for col_let, w in col_widths.items():
        ws_in.column_dimensions[col_let].width = w

    wb.save(output_path)
    print(f"Generated: {output_path}")


if __name__ == "__main__":
    build_workbook()
