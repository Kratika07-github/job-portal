"""Vendor contacts (sheet, reach, best contact): python -m unittest tests.test_vendor_contacts -v"""

import tempfile
import unittest
import zipfile
from pathlib import Path

from app.targets.contacts import channel, companies_matching, is_staffing, contact_from_row, location_match, rank, read_sheet, read_xlsx, tech_match


def _row(**kw):
    base = {"vendor": "Acme Staffing Inc.", "name": "Asha Rao", "role": "Recruiter / HR", "priority": "P1",
            "linkedin_url": "linkedin.com/in/asha-rao"}
    base.update(kw)
    return base


def _xlsx(path, rows, sheets=("Contacts",)):
    shared, idx = [], {}

    def s(v):
        if v not in idx:
            idx[v] = len(shared)
            shared.append(v)
        return idx[v]

    cols = "ABCDEFGHIJKLMNOP"
    sheet_rows = "".join(
        f'<row r="{r + 1}">' + "".join(f'<c r="{cols[i]}{r + 1}" t="s"><v>{s(v)}</v></c>' for i, v in enumerate(row) if v)
        + "</row>" for r, row in enumerate(rows))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        names = "".join(f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(sheets))
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rns}><sheets>{names}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i + 1}" Target="worksheets/sheet{i + 1}.xml" Type="x"/>' for i in range(len(sheets)))
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + rels + "</Relationships>")
        for i in range(1, len(sheets)):  # the other sheets: one row that is not a contact
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", f'<worksheet {ns}><sheetData><row r="1"><c r="A1" t="inlineStr">'
                       f'<is><t>company</t></is></c></row></sheetData></worksheet>')
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{v}</t></si>" for v in shared) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{sheet_rows}</sheetData></worksheet>")


class VendorContacts(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def test_work_email_wins_over_personal(self):
        c = contact_from_row(_row(work_email="asha@acme.com", personal_email="asha@gmail.com"))
        assert c["work_email"] == "asha@acme.com" and c["personal_email"] == "asha@gmail.com"
        assert channel(c) == "work_email"


    def test_email_column_split_by_status(self):
        assert contact_from_row(_row(email="a@acme.com", email_status="Valid (work)"))["work_email"] == "a@acme.com"
        c = contact_from_row(_row(email="a@gmail.com", email_status="Valid (personal)"))
        assert c["personal_email"] == "a@gmail.com" and c["work_email"] is None and channel(c) == "personal_email"
        assert contact_from_row(_row(email="a@acme.com", email_status="Work, not verified"))["work_email"] == "a@acme.com"


    def test_linkedin_only_and_key(self):
        c = contact_from_row(_row(email="not an email"))
        assert channel(c) == "linkedin"
        assert c["linkedin_url"] == "https://linkedin.com/in/asha-rao"
        assert c["contact_key"] == "https://linkedin.com/in/asha-rao"
        assert c["vendor_key"] == "acme staffing"


    def test_row_without_vendor_or_reach_is_skipped(self):
        assert contact_from_row({"name": "x", "work_email": "x@y.com"}) is None
        assert contact_from_row({"vendor": "Acme", "name": "Nobody"}) is None
        phone_only = contact_from_row({"vendor": "Acme", "name": "P", "phone": "+1 555 0100"})
        assert phone_only and channel(phone_only) is None and phone_only["contact_key"] == "acme|p"


    def test_none_text_is_empty(self):
        c = contact_from_row(_row(tech="None", location="nan", work_email="a@acme.com"))
        assert c["tech"] is None and c["location"] is None


    def test_tech_and_location_match(self):
        assert tech_match("SAP", "sap", "SAP FICO Consultant")
        assert tech_match("Salesforce", None, "Salesforce Developer")
        assert not tech_match("SAP", "salesforce", "Salesforce Developer")
        assert location_match("Hyderabad, India", "India")
        assert location_match("Dallas, Texas, USA", "United States")
        assert not location_match("London", "India")


    def test_rank_order(self):
        people = [
            contact_from_row(_row(name="Leader", role="Leadership", work_email="l@acme.com", linkedin_url="li/l")),
            contact_from_row(_row(name="Li Only", linkedin_url="li/x")),
            contact_from_row(_row(name="Personal", personal_email="p@gmail.com", linkedin_url="li/p")),
            contact_from_row(_row(name="Recruiter", work_email="r@acme.com", linkedin_url="li/r")),
            contact_from_row(_row(name="Sap Recruiter", work_email="s@acme.com", tech="SAP", linkedin_url="li/s")),
            contact_from_row(_row(name="P2 Sap", work_email="t@acme.com", tech="SAP", priority="P2", linkedin_url="li/t")),
        ]
        names = [c["name"] for c in rank(people, role_family="sap", title="SAP ABAP Developer")]
        assert names == ["Sap Recruiter", "P2 Sap", "Recruiter", "Leader", "Personal", "Li Only"]
        assert rank(people)[0]["channel"] == "work_email"


    def test_read_xlsx_with_gaps(self):
        p = self.tmp / "c.xlsx"
        _xlsx(p, [["Vendor", "Name", "Work_Email", "LinkedIn_URL"], ["Acme", "Asha", "", "li/a"], ["Beta", "", "b@beta.io", ""]])
        rows = read_xlsx(p)
        assert rows == [{"vendor": "Acme", "name": "Asha", "work_email": "", "linkedin_url": "li/a"},
                        {"vendor": "Beta", "name": "", "work_email": "b@beta.io", "linkedin_url": ""}]
        assert read_sheet(p) == rows


    def test_companies_matching(self):
        got = companies_matching(["Acme Staffing, Inc.", "ACME STAFFING", "Beta Corp", None, ""], {"acme staffing"})
        self.assertEqual(got, ["ACME STAFFING", "Acme Staffing, Inc."])

    def test_contacts_sheet_is_read_even_when_not_first(self):
        p = self.tmp / "two.xlsx"
        _xlsx(p, [["Company"], ["Acme"]], sheets=("Companies", "Contacts"))
        # put the contact rows in the second sheet ("Contacts") and a one-cell sheet first ("Companies")
        with zipfile.ZipFile(p) as z:
            files = {n: z.read(n) for n in z.namelist()}
        files["xl/worksheets/sheet1.xml"], files["xl/worksheets/sheet2.xml"] = files["xl/worksheets/sheet2.xml"], files["xl/worksheets/sheet1.xml"]
        with zipfile.ZipFile(p, "w") as z:
            for n, b in files.items():
                z.writestr(n, b)
        self.assertEqual(read_xlsx(p), [{"company": "Acme"}])  # the Contacts sheet, not the first one

    def test_is_staffing(self):
        self.assertTrue(is_staffing("Staffing Prime"))
        self.assertTrue(is_staffing("Recruitment agency"))
        self.assertFalse(is_staffing("End Client / Product"))
        self.assertFalse(is_staffing("MSP / VMS"))
        self.assertFalse(is_staffing(None))

    def test_read_csv(self):
        p = self.tmp / "c.csv"
        p.write_text("Vendor,Name,Email,Email_Status\nAcme,Asha,a@acme.com,Valid (work)\n", encoding="utf-8")
        c = contact_from_row(read_sheet(p)[0])
        assert c["work_email"] == "a@acme.com"


if __name__ == "__main__":
    unittest.main()
