"""Browser acceptance against a local, branch-only Streamlit instance."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import openpyxl
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw, TemporaryDirectory() as tmp:
    browser = pw.chromium.launch(executable_path=os.environ["CHROME_BIN"], args=["--no-sandbox"])
    for lang, theme, width in [("en", "dark", 1440), ("fr", "light", 390)]:
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.goto(f"http://localhost:8501/?version=v2&page=historical-risk&lang={lang}&theme={theme}")
        upload = page.locator('input[type=file]').first
        report = page.get_by_test_id("stDownloadButton")
        rf = page.get_by_role("spinbutton", name="Annual risk-free rate (%)" if lang=="en" else "Taux sans risque annuel (%)", exact=True)
        def send(name, data):
            upload.set_input_files({"name":name,"mimeType":"text/csv","buffer":data})
            expect(page.get_by_test_id("stAlert").filter(has_text=name)).to_be_visible(timeout=60000)
        csv = b"date,A,B\n2024-01-01,100,100\n2024-02-01,90,100\n2024-03-01,105,100\n"
        send("first.csv", csv)
        weight = page.get_by_role("spinbutton", name="A (%)", exact=True)
        sharpe = page.get_by_test_id("stMetric").filter(has_text="Sharpe").get_by_test_id("stMetricValue")
        before = sharpe.inner_text()
        weight.fill("75")
        weight.press("Enter")
        expect(sharpe).not_to_have_text(before)
        before = sharpe.inner_text()
        rf.fill("4")
        rf.press("Enter")
        expect(sharpe).not_to_have_text(before)
        send("replacement.csv", csv.replace(b",B",b",C"))
        expect(weight).to_have_value("50.00")
        expect(rf).to_have_value("2.00")
        # The inputs precede the deferred download in the Streamlit render.
        # Wait for the replacement dataset's script to finish publishing its controls.
        expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
        button = report.get_by_role("button")
        button.scroll_into_view_if_needed()
        expect(button).to_be_enabled()
        with page.expect_download() as event:
            button.click()
        file = Path(tmp)/event.value.suggested_filename
        event.value.save_as(file)
        book = openpyxl.load_workbook(file)
        assert file.name=="portfolio_risk_report.xlsx" and len(book.sheetnames)==8
        assert book["Weights"]["B2"].value==.5
        assert any("replacement.csv" in str(c.value) for row in book["Portfolio_Summary"] for c in row)
        send("invalid.csv", b"\xffbad")
        expect(report).to_have_count(0)
        send("recovered.csv", csv)
        expect(report).to_be_visible()
        page.get_by_test_id("stFileChipDeleteBtn").get_by_role("button").click()
        sample = "Synthetic sample" if lang=="en" else "Exemple synthétique"
        expect(page.get_by_test_id("stAlert").filter(has_text=sample)).to_be_visible()
        send("reset.csv", csv)
        page.get_by_role("button",name="Use synthetic sample" if lang=="en" else "Utiliser l’exemple synthétique").click()
        expect(page.get_by_test_id("stAlert").filter(has_text=sample)).to_be_visible()
        print("Browser acceptance passed",lang,theme,width)
        page.close()
    browser.close()
