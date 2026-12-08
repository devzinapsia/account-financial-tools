"""Fiscal consistency checks on an extracted invoice and comparison helpers."""

import datetime
import re
import unicodedata

_CUIT_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)

# Letters an issuer can emit, by its VAT condition (ARCA rules).
LETTERS_BY_ISSUER_CONDITION = {
    "responsable_inscripto": {"A", "B", "M", "E", "T"},
    "monotributo": {"C"},
    "exento": {"C", "E"},
    "foreign": {"none"},
}


def normalize_cuit(value):
    """Digits of a CUIT, or None."""
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits or None


def is_valid_cuit(value):
    """True when ``value`` is an 11-digit CUIT with a valid check digit."""
    digits = normalize_cuit(value)
    if not digits or len(digits) != 11:
        return False
    total = sum(int(d) * w for d, w in zip(digits[:10], _CUIT_WEIGHTS, strict=True))
    check = 11 - (total % 11)
    if check == 11:
        check = 0
    elif check == 10:
        return False
    return check == int(digits[10])


def normalize_text(value):
    """Lowercase, accent-free, single-spaced text without punctuation."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def totals_check(data, tolerance):
    """Lines plus the taxes added on top must equal the document total.

    Letter independent: tax rows flagged ``included_in_line_prices`` (e.g.
    "IVA contenido" on B documents) are not added again.

    :return: (ok, detail). ok is None when there is not enough data.
    """
    total = _num((data.get("totals") or {}).get("total"))
    lines = data.get("lines") or []
    subtotals = [_num(line.get("subtotal")) for line in lines]
    if total is None or not lines or any(s is None for s in subtotals):
        return None, "not enough data (total or line subtotals missing)"
    lines_sum = sum(subtotals)
    added_taxes = sum(
        _num(tax.get("amount")) or 0.0
        for tax in data.get("taxes") or []
        if not tax.get("included_in_line_prices")
    )
    computed = round(lines_sum + added_taxes, 2)
    difference = round(computed - total, 2)
    ok = abs(difference) <= tolerance
    detail = "lines %.2f + taxes %.2f = %.2f vs total %.2f (difference %.2f)" % (
        lines_sum,
        added_taxes,
        computed,
        total,
        difference,
    )
    return ok, detail


def letter_check(data):
    """Letter coherent with the issuer VAT condition. (ok, detail); ok None = unknown."""
    letter = (data.get("document") or {}).get("letter")
    condition = (data.get("issuer") or {}).get("vat_condition")
    allowed = LETTERS_BY_ISSUER_CONDITION.get(condition)
    if not allowed or letter in (None, "unknown"):
        return None, "letter %s / issuer condition %s" % (letter, condition)
    ok = letter in allowed
    return ok, "letter %s with issuer condition %s" % (letter, condition)


def run_checks(data, tolerance=1.0, company_cuit=None, today=None):
    """Run every check on a schema-valid extraction.

    :return: list of dicts ``{"check", "ok", "detail"}``; ok is True, False or
        None (could not be evaluated).
    """
    today = today or datetime.date.today()
    results = []

    def add(name, ok, detail=""):
        results.append({"check": name, "ok": ok, "detail": detail})

    issuer = data.get("issuer") or {}
    receiver = data.get("receiver") or {}
    document = data.get("document") or {}

    if issuer.get("vat_condition") == "foreign":
        add("issuer_cuit", None, "foreign issuer")
    elif issuer.get("vat"):
        add("issuer_cuit", is_valid_cuit(issuer["vat"]), "check digit of %s" % issuer["vat"])
    else:
        add("issuer_cuit", False, "missing")

    if receiver.get("vat"):
        ok = is_valid_cuit(receiver["vat"])
        detail = "check digit"
        if ok and company_cuit:
            ok = normalize_cuit(receiver["vat"]) == normalize_cuit(company_cuit)
            detail = "receiver CUIT %s the company CUIT" % ("matches" if ok else "does NOT match")
        add("receiver_cuit", ok, detail)
    else:
        add("receiver_cuit", None, "missing")

    ok, detail = totals_check(data, tolerance)
    add("totals", ok, detail)

    ok, detail = letter_check(data)
    add("letter", ok, detail)

    issue_date = document.get("issue_date")
    if issue_date:
        try:
            parsed = datetime.date.fromisoformat(issue_date)
            add("issue_date", parsed <= today, "%s %s" % (issue_date, "in the future" if parsed > today else ""))
        except ValueError:
            add("issue_date", False, "invalid date %s" % issue_date)
    else:
        add("issue_date", False, "missing")

    pos, number = document.get("point_of_sale"), document.get("number")
    if issuer.get("vat_condition") != "foreign":
        ok = bool(pos and number and pos.isdigit() and number.isdigit() and len(pos) <= 5 and len(number) <= 8)
        add("document_number", ok, "%s-%s" % (pos, number))

    if document.get("auth_type") in ("CAE", "CAEA"):
        code = document.get("auth_code") or ""
        add("auth_code", code.isdigit() and len(code) == 14, "%s %s" % (document.get("auth_type"), code))
    return results


def summary_fields(data):
    """Flatten the key values used to compare providers (and expected values)."""
    document = data.get("document") or {}
    issuer = data.get("issuer") or {}
    totals = data.get("totals") or {}
    taxes = data.get("taxes") or []

    def as_int(value):
        digits = re.sub(r"\D", "", value or "")
        return int(digits) if digits else None

    perceptions = round(
        sum(_num(t.get("amount")) or 0.0 for t in taxes if t.get("tax_kind", "").endswith("perception")), 2
    )
    vat = round(sum(_num(t.get("amount")) or 0.0 for t in taxes if t.get("tax_kind") == "vat"), 2)
    return {
        "is_invoice": data.get("is_invoice"),
        "processable": data.get("processable"),
        "doc_type_code": as_int(document.get("doc_type_code")),
        "internal_type": document.get("internal_type"),
        "letter": document.get("letter"),
        "point_of_sale": as_int(document.get("point_of_sale")),
        "number": as_int(document.get("number")),
        "issue_date": document.get("issue_date"),
        "due_date": document.get("due_date"),
        "auth_code": document.get("auth_code"),
        "currency": document.get("currency"),
        "exchange_rate": _num(document.get("exchange_rate")),
        "issuer_vat": normalize_cuit(issuer.get("vat")),
        "issuer_name": normalize_text(issuer.get("name")),
        "issuer_vat_condition": issuer.get("vat_condition"),
        "receiver_vat": normalize_cuit((data.get("receiver") or {}).get("vat")),
        "lines_count": len(data.get("lines") or []),
        "vat_amount": vat,
        "perceptions_amount": perceptions,
        "net_taxed": _num(totals.get("net_taxed")),
        "total": _num(totals.get("total")),
        "purchase_order_refs": sorted((data.get("references") or {}).get("purchase_order_refs") or []),
    }


def values_equal(left, right, tolerance=0.01):
    """Compare two summary values (numbers with tolerance, text normalized)."""
    if isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool):
        return abs(left - right) <= tolerance
    if isinstance(left, str) and isinstance(right, str):
        return normalize_text(left) == normalize_text(right)
    return left == right
