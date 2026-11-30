"""Exercise file selection and repricing in the modern bond workspace."""
import os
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
    page.get_by_role("combobox",name="Yield convention").click()
    page.get_by_role("option",name="Audit supplied YTM").click()
    expect(page.get_by_text("Reconciled quotes · 0/1")).to_be_visible()
    page.get_by_role("button",name="Use synthetic sample").click()
    expect(page.get_by_text("Synthetic sample",exact=True)).to_be_visible()
    browser.close()
