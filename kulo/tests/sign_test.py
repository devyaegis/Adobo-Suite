"""Certificate signatures in Kulo: click an empty signature field -> sign -> a signed copy opens; clicking the signed
field shows who signed and that nothing changed; Check Signatures; an unedited signed file saved again stays signed.
Uses a throwaway self-signed certificate (dahon.sign.make_test_certificate)."""
import os
import sys
import tempfile

os.environ["SARSA_HOME"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".no-sarsa")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

import dahon  # noqa: E402
from dahon import sign  # noqa: E402
from kulo import app as fapp, dialogs  # noqa: E402
from kulo.document import DocModel  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["KULO_SETTINGS"] = os.path.join(tmp, "settings.ini")
if not sign.available():
    print("sign_test skipped (pyHanko isn't installed)")
    sys.exit(0)

pfx = os.path.join(tmp, "me.pfx")
with open(pfx, "wb") as f:
    f.write(sign.make_test_certificate("Maria Santos", "secret"))
# a contract with an empty signature field (made by pyHanko, as another app would)
d = dahon.open()
p = d.new_page()
p.insert_text((72, 100), "Service agreement", fontsize=18)
src = os.path.join(tmp, "contract.pdf")
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter  # noqa: E402
from pyhanko.sign import fields  # noqa: E402
import io  # noqa: E402
w = IncrementalPdfFileWriter(io.BytesIO(d.tobytes(garbage=1)))
fields.append_signature_field(w, fields.SigFieldSpec("ClientSignature", on_page=0, box=(72, 600, 272, 660)))
buf = io.BytesIO()
w.write(buf)
with open(src, "wb") as f:
    f.write(buf.getvalue())

shown = []
QMessageBox.information = staticmethod(lambda *a, **k: shown.append(a[2]) or QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: shown.append("WARNING " + a[2]) or QMessageBox.Ok)
out = os.path.join(tmp, "contract_signed.pdf")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out, "PDF (*.pdf)"))


class FakeDialog(dialogs.CertSignDialog):
    def exec(self):
        self.path.setText(pfx)
        self.password.setText(self.wrong if hasattr(self, "wrong") else "secret")
        self.reason.setText("I agree to the terms")
        self.location.setText("Quezon City")
        self.accept()
        return self.result()


fapp.CertSignDialog = FakeDialog
qapp = QApplication([])
win = fapp.MainWindow([src])
win.show()
qapp.processEvents()
v = win.view()
wdg = next(v._page(0).widgets())
assert wdg.field_type == dahon.PDF_WIDGET_TYPE_SIGNATURE and wdg.field_name == "ClientSignature"

# a wrong password is refused in the dialog (nothing is signed)
bad = FakeDialog(win, "ClientSignature")
bad.wrong = "nope"
assert not bad.exec() and "wrong password" in bad.err.text().lower(), bad.err.text()

# clicking the empty field signs it
n_tabs = win.tabs.count()
v._fill_widget(0, wdg.xref)
qapp.processEvents()
assert os.path.isfile(out) and win.tabs.count() == n_tabs + 1, "a signed copy is saved and opened"
sigs = sign.signatures(open(out, "rb").read())
assert len(sigs) == 1 and sigs[0]["field"] == "ClientSignature" and sigs[0]["signer"] == "Maria Santos"
assert sigs[0]["intact"] and sigs[0]["covers_all"] and sigs[0]["reason"] == "I agree to the terms", sigs[0]
print("signed by clicking the field:", sigs[0]["summary"])

# the signed copy: clicking the field shows the signature's status
v2 = win.view()
w2 = next(v2._page(0).widgets())
shown.clear()
v2._fill_widget(0, w2.xref)
assert shown and "Maria Santos" in shown[0] and "unchanged" in shown[0], shown
shown.clear()
win.check_signatures()
assert shown and "ClientSignature" in shown[0] and "unchanged" in shown[0], shown
print("status shown:", shown[0].splitlines()[0][:110])

# saved again without edits: still signed; edited: the signature no longer covers the document
again = os.path.join(tmp, "again.pdf")
m = DocModel(out)
m.save(again)
s2 = sign.signatures(open(again, "rb").read())
assert s2 and s2[0]["intact"] and s2[0]["covers_all"], s2
m.edit(lambda doc: doc[0].insert_text((72, 300), "changed afterwards", fontsize=12))
edited = os.path.join(tmp, "edited.pdf")
m.save(edited)
s3 = sign.signatures(open(edited, "rb").read())
assert not s3 or not (s3[0]["intact"] and s3[0]["covers_all"]), s3
print("re-saved unchanged: still valid; edited: flagged ->", (s3[0]["summary"] if s3 else "signature removed"))

# Document -> Sign with Certificate (no field): an invisible signature
plain = os.path.join(tmp, "plain.pdf")
dahon.open(src).save(plain)
win.open_file(plain)
out2 = os.path.join(tmp, "plain_signed.pdf")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out2, "PDF (*.pdf)"))
assert win.sign_with_certificate()
s4 = sign.signatures(open(out2, "rb").read())
assert any(s["intact"] and s["signer"] == "Maria Santos" for s in s4), s4
# a second signature leaves the first one "unchanged since" (signing again is allowed after signing)
twice = sign.sign_pdf(open(out2, "rb").read(), pfx, "secret")
s5 = sign.signatures(twice)
assert len(s5) == 2 and all(s["intact"] and s["covers_all"] for s in s5), s5

# an edit (a redaction) then Save: the file is compacted, so the removed text isn't left in it
import pikepdf  # noqa: E402
sec = os.path.join(tmp, "secret.pdf")
dd = dahon.open()
dd.new_page().insert_text((72, 100), "SECRETWORD here", fontsize=12)
dd.save(sec)
rm = DocModel(sec)


def redact(doc):
    pg = doc[0]
    for r in pg.search_for("SECRETWORD"):
        pg.add_redact_annot(r)
    pg.apply_redactions()


rm.edit(redact)
rm.save(sec)
with pikepdf.open(sec) as pdf:
    assert not any(isinstance(o, pikepdf.Stream) and b"SECRET" in o.read_bytes() for o in pdf.objects)
assert "SECRETWORD" not in dahon.open(sec)[0].get_text()

# a protected signed file: checked as opened (with its password); Save writes it back unchanged, still signed
from pyhanko.sign import signers  # noqa: E402
prot = os.path.join(tmp, "protected.pdf")
dahon.open(plain).save(prot, encryption=dahon.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
pw = IncrementalPdfFileWriter(io.BytesIO(open(prot, "rb").read()))
pw.encrypt("pw")
pbuf = io.BytesIO()
signers.PdfSigner(signers.PdfSignatureMetadata(field_name="Sig"), signer=sign.load_signer(pfx, "secret")
                  ).sign_pdf(pw, output=pbuf)
with open(prot, "wb") as f:
    f.write(pbuf.getvalue())
pm = DocModel(prot, password="pw")
ps = sign.signatures(*pm.signature_bytes())
assert ps and all(s["intact"] and s["covers_all"] for s in ps), ps
pm.save(again)
assert open(again, "rb").read() == open(prot, "rb").read(), "an unchanged file is written back byte for byte"
print("sign_test ok")
