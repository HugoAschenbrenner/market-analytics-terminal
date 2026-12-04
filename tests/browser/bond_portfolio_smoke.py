"""Exercise file selection and repricing in the modern bond workspace."""
import os
import tempfile
from pathlib import Path
import openpyxl
from playwright.sync_api import expect, sync_playwright

CSV = b"""bond_id,issuer,currency,coupon_rate,maturity_date,issue_date,frequency,clean_price,yield_to_maturity,notional,rating,sector,spread_bps,curve_bucket
A,Test,EUR,0.04,2050-06-30,2024-02-13,2,101.25,0.09,1000000,A,Corporate,100,10Y+
"""
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ["CHROME_BIN"], args=["--no-sandbox"])
    page = browser.new_page()
    page.goto("http://localhost:8501/?version=v2&page=bond-portfolio")
    page.locator("input[type=file]").set_input_files({"name":"contract.csv","mimeType":"text/csv","buffer":CSV})
    expect(page.get_by_text("User-provided, unverified · contract.csv")).to_be_visible(timeout=60000)
    expect(page.get_by_text("Reconciled quotes · 1/1")).to_be_visible()
    app = page.get_by_test_id("stApp")
    expect(app).to_have_attribute("data-test-script-state", "notRunning")
    convention = page.get_by_role("combobox", name="Yield convention")
    convention.fill("Audit supplied YTM")
    convention.press("Enter")
    expect(page.get_by_text("Reconciled quotes · 0/1")).to_be_visible()
    replacement = CSV.replace(b"A,Test,", b"B,=1+1,").replace(b"1000000",b"2000000")
    page.locator("input[type=file]").set_input_files({"name":"second.csv","mimeType":"text/csv","buffer":replacement})
    expect(page.get_by_text("User-provided, unverified · second.csv")).to_be_visible()
    expect(page.get_by_text("Reconciled quotes · 1/1")).to_be_visible()
    shock = page.get_by_role("spinbutton",name="spread shock (bp)",exact=False)
    expect(app).to_have_attribute("data-test-script-state", "notRunning")
    shock.fill("5000")
    shock.press("Enter")
    worst = page.get_by_test_id("stMetric").filter(has_text="Worst scenario · Credit spread curve stress")
    expect(worst).to_be_visible()
    expect(app).to_have_attribute("data-test-script-state", "notRunning")
    visible = worst.get_by_test_id("stMetricValue").inner_text()
    with page.expect_download() as event:
        page.get_by_test_id("stDownloadButton").get_by_role("button").click()
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp)/event.value.suggested_filename
        event.value.save_as(file)
        book = openpyxl.load_workbook(file)
        assert file.name == "fixed_income_risk_report.xlsx" and len(book.sheetnames)==7
        rows = list(book["Scenario_PnL"].values)
        scenario = dict(zip(rows[0],rows[-1]))
        assert visible == f"{scenario['estimated_pnl']:,.2f} EUR"
        assert scenario["weighted_spread_shock_bps"] == 5000
        assert "second.csv" in str(list(book["Summary"].values))
        print("004B downloaded latest credit P&L:", scenario["estimated_pnl"], flush=True)
    page.get_by_test_id("stFileChipDeleteBtn").get_by_role("button").click()
    expect(page.get_by_text("Synthetic sample",exact=True)).to_be_visible()
    browser.close()
