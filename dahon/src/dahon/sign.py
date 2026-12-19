"""Digital signatures with a certificate (PAdES, through pyHanko; MIT): sign a document with a .pfx / .p12 file into
an existing signature field, a new visible one, or invisibly; and check the signatures a document carries.

Signing is the last thing done to a file: it's written as an incremental update on top of the document's bytes, so
the signed bytes stay exactly as they were signed (any later change shows up as "changed after signing").

    data = dahon.sign.sign_pdf(doc.tobytes(garbage=1), "me.pfx", "secret", field="Signature1")
    for s in dahon.sign.signatures(data): print(s["signer"], s["intact"], s["trusted"])
"""
from __future__ import annotations

import io


class SigningError(RuntimeError):
    """The certificate can't be used (wrong password, not a certificate with a private key ...)."""


def available() -> bool:
    try:
        import pyhanko.sign  # noqa: F401
        return True
    except ImportError:
        return False


def _quiet():
    import logging
    for name in ("pyhanko", "pyhanko_certvalidator"):     # problems are reported in results and errors instead
        logging.getLogger(name).setLevel(logging.CRITICAL)


def load_signer(pfx: str | bytes, password: str = ""):
    from pyhanko.sign import signers
    _quiet()
    pw = (password or "").encode("utf-8") or None
    try:
        if isinstance(pfx, (bytes, bytearray)):
            import os
            import tempfile
            fd, tmp = tempfile.mkstemp(suffix=".pfx")
            with os.fdopen(fd, "wb") as f:
                f.write(pfx)
            try:
                signer = signers.SimpleSigner.load_pkcs12(tmp, passphrase=pw)
            finally:
                os.remove(tmp)
        else:
            signer = signers.SimpleSigner.load_pkcs12(pfx, passphrase=pw)
    except Exception as e:                               # noqa: BLE001 - pyHanko raises many kinds
        raise SigningError(f"can't use this certificate: {e}") from e
    if signer is None:
        raise SigningError("can't use this certificate: wrong password, or no private key in the file")
    return signer


def signer_name(signer) -> str:
    try:
        return signer.signing_cert.subject.native.get("common_name") or signer.signing_cert.subject.human_friendly
    except Exception:                                    # noqa: BLE001
        return ""


def sign_pdf(data: bytes, pfx: str | bytes, password: str = "", field: str | None = None, page: int = 0,
             rect=None, reason: str | None = None, location: str | None = None, name: str | None = None) -> bytes:
    """`data` signed with the certificate in `pfx`. `field`: the signature field to fill (made if it doesn't exist:
    on `page` at `rect`, PDF points (x0, y0, x1, y1) from the bottom left, or invisible without a rect)."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    signer = load_signer(pfx, password)
    w = IncrementalPdfFileWriter(io.BytesIO(data), strict=False)
    existing = {f[0] for f in fields.enumerate_sig_fields(w)}
    field = field or next((f"Signature{k}" for k in range(1, 1000) if f"Signature{k}" not in existing))
    if field not in existing:
        spec = fields.SigFieldSpec(sig_field_name=field, on_page=page,
                                   box=tuple(round(float(v), 2) for v in rect) if rect else None)
        fields.append_signature_field(w, spec)
    meta = signers.PdfSignatureMetadata(field_name=field, reason=reason or None, location=location or None,
                                        name=name or signer_name(signer) or None)
    out = io.BytesIO()
    signers.PdfSigner(meta, signer=signer).sign_pdf(w, output=out)
    return out.getvalue()


def signatures(data: bytes, password: str | None = None) -> list[dict]:
    """Each signature: field, signer, when, reason, location, intact (the signed bytes are unchanged),
    covers_all (nothing was changed after signing), trusted (the certificate chains to a trusted root here),
    summary (one line to show)."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    _quiet()
    r = PdfFileReader(io.BytesIO(data), strict=False)
    if r.encrypted:                                      # a protected file: checked as it is, with its password
        r.decrypt((password or "").encode("utf-8"))
    out = []
    for sig in r.embedded_signatures:
        info = {"field": sig.field_name, "signer": "", "when": None, "reason": None, "location": None,
                "intact": False, "covers_all": False, "trusted": False, "summary": ""}
        try:
            cert = sig.signer_cert
            info["signer"] = cert.subject.native.get("common_name") or cert.subject.human_friendly
        except Exception:                                # noqa: BLE001
            pass
        sd = sig.sig_object
        info["reason"] = str(sd.get("/Reason")) if "/Reason" in sd else None
        info["location"] = str(sd.get("/Location")) if "/Location" in sd else None
        try:
            st = validate_pdf_signature(sig, ValidationContext(allow_fetching=False))
            info["intact"] = bool(st.intact and st.valid)
            info["trusted"] = bool(st.trusted)
            info["when"] = st.signer_reported_dt
            cov = getattr(st, "coverage", None)
            info["covers_all"] = cov is not None and cov.name == "ENTIRE_FILE"
            if not info["covers_all"]:
                info["covers_all"] = getattr(st, "modification_level", None) is not None and \
                    (st.modification_level.name in ("NONE", "LTA_UPDATES") or
                     # another signature or filled-in form fields after it, which signing allows
                     (st.modification_level.name == "FORM_FILLING" and getattr(st, "docmdp_ok", False)))
        except Exception as e:                           # noqa: BLE001 - a broken signature: reported, not raised
            info["summary"] = f"can't be checked: {e}"
        if not info["summary"]:
            parts = [f"Signed by {info['signer'] or 'unknown'}"]
            if info["when"]:
                parts.append(info["when"].strftime("on %d %b %Y, %H:%M"))
            parts.append("— the document is unchanged since" if info["intact"] and info["covers_all"] else
                         "— the signed part is intact, but the document was changed after signing"
                         if info["intact"] else "— the signature doesn't match the document")
            if info["intact"] and not info["trusted"]:
                parts.append("(the certificate isn't from an authority this computer trusts)")
            info["summary"] = " ".join(parts)
        out.append(info)
    return out


def make_test_certificate(name: str = "Test Signer", password: str = "test") -> bytes:
    """A self-signed certificate with its key, as .pfx bytes (for trying signing out; not trusted by anyone)."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(name.encode(), key, cert, None,
                                                 serialization.BestAvailableEncryption(password.encode()))
