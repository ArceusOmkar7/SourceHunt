from app.extract import ground
from app.models import CertClaim, SupplierExtraction
from app.text import domain_of, norm_number, similarity


def test_accents_and_suffixes_are_ignored():
    assert similarity("TÜV SÜD South Asia Pvt Ltd", "TUV SUD") >= 0.85
    assert similarity("BSI Group India Pvt. Ltd.", "BSI") >= 0.85


def test_different_bodies_do_not_match():
    assert similarity("Bureau Veritas", "Intertek") < 0.85
    assert similarity("Quality Council of India", "Quality Systems India") < 0.85


def test_numbers_and_domains_normalise():
    assert norm_number("CM/L-123 4567") == "CML1234567"
    assert domain_of("https://www.Example.com/about") == "example.com"


def test_grounding_recovers_bis_number_and_missing_city():
    page = "Alpha Steels, Makarpura, Vadodara 390010. Licence CM/L-7654321 under IS 1786."
    ex = SupplierExtraction(is_manufacturer=True,
                            certifications=[CertClaim(standard="BIS licence CM/L-7654321 for IS 1786")])
    out = ground(ex, page)
    assert out.certifications[0].standard == "BIS licence"
    assert out.certifications[0].number == "CM/L-7654321"
    assert out.city == "Vadodara" and out.state == "Gujarat"


def test_grounding_drops_business_registrations_and_standard_numbers():
    """Found on a real supplier site: GST/IEC listed as 'certifications', IS 1786 given as a BIS number."""
    page = "GST No. 24AADFB3069K1ZI. Import Export Code 3412000123. BIS/ISI licence under IS 1786:2008."
    ex = SupplierExtraction(is_manufacturer=True, certifications=[
        CertClaim(standard="GST No.", number="24AADFB3069K1ZI"),
        CertClaim(standard="Import Export Code (IEC)", number="3412000123"),
        CertClaim(standard="BIS/ISI Licence", number="IS 1786:2008"),
    ])
    out = ground(ex, page).certifications
    assert [c.standard for c in out] == ["BIS/ISI Licence"]
    assert out[0].number is None and out[0].scope == "IS 1786:2008"


def test_grounding_drops_invented_numbers_and_issuers():
    page = "We are ISO 9001 certified by TÜV SÜD, certificate QMS-12345. Licence CM/L 7654321."
    ex = SupplierExtraction(
        is_manufacturer=True,
        certifications=[
            CertClaim(standard="ISO 9001", number="QMS-12345", issuer="TUV SUD"),
            CertClaim(standard="ISO 14001", number="ENV-99999", issuer="Imaginary Certifiers"),
            CertClaim(standard="ISO 9001", number="QMS-12345", issuer="TUV SUD"),
        ],
    )
    out = ground(ex, page).certifications
    assert len(out) == 2
    assert out[0].number == "QMS-12345" and out[0].issuer == "TUV SUD"
    assert out[1].number is None and out[1].issuer is None
