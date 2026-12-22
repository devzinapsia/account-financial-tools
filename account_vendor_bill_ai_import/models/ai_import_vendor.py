import logging
import re

from markupsafe import Markup

from odoo import api, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from ..ai_import_core import checks
from .ai_import_file import INFO, REVIEW

_logger = logging.getLogger(__name__)

# Legal forms dropped before comparing company names ("Acme S.A." == "ACME SA").
LEGAL_FORMS = {
    "sa", "srl", "sas", "sau", "saci", "sacif", "sacifi", "sacifia", "sca", "sh", "se", "sc",
    "ltda", "inc", "llc", "ltd", "corp", "gmbh", "spa", "bv", "nv", "plc", "sl", "slu",
}  # fmt: skip
LEGAL_PHRASES = (
    "sociedad anonima unipersonal",
    "sociedad anonima",
    "sociedad de responsabilidad limitada",
    "sociedad por acciones simplificada",
    "sociedad de hecho",
)
MAX_NAME_CANDIDATES = 200

# AFIP responsibility of a new vendor, from the VAT condition printed on the invoice.
RESPONSIBILITY_XMLIDS = {
    "responsable_inscripto": "l10n_ar.res_IVARI",
    "monotributo": "l10n_ar.res_RM",
    "exento": "l10n_ar.res_IVAE",
    "no_alcanzado": "l10n_ar.res_IVA_NO_ALC",
    "consumidor_final": "l10n_ar.res_CF",
    "foreign": "l10n_ar.res_EXT_Prov",
}


def normalize_company_name(value):
    """Company name key: accent and punctuation free, without legal forms."""
    text = checks.normalize_text(value)
    for phrase in LEGAL_PHRASES:
        text = re.sub(r"\b%s\b" % phrase, " ", text)
    # "s a" / "s r l" (from "S.A." / "S.R.L.") become "sa" / "srl".
    words, merged, letters = text.split(), [], []
    for word in words + [""]:
        if len(word) == 1:
            letters.append(word)
            continue
        if letters:
            merged.append("".join(letters))
            letters = []
        if word:
            merged.append(word)
    return " ".join(word for word in merged if word not in LEGAL_FORMS)


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    # -- vendor ------------------------------------------------------------------------

    def _is_foreign_issuer(self, issuer):
        country = (issuer.get("country_code") or "").upper()
        return issuer.get("vat_condition") == "foreign" or (country and country != "AR")

    def _resolve_vendor(self, data, warnings):
        """Find the vendor of the invoice, or create it. Returns a partner (maybe empty).

        Order: CUIT (normalized, valid check digit), then normalized company name.
        Ambiguous matches are never assigned. A new vendor is created only with a
        valid CUIT, or for a foreign issuer with a name.
        """
        env = self._env_as_creator()
        issuer = data["issuer"]
        name = (issuer.get("name") or "").strip()
        cuit = checks.normalize_cuit(issuer.get("vat"))
        valid_cuit = cuit if checks.is_valid_cuit(cuit) else None
        foreign = self._is_foreign_issuer(issuer)

        if valid_cuit:
            candidates = self._vendors_by_cuit(env, valid_cuit)
            if len(candidates) == 1:
                return candidates
            if len(candidates) > 1:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "Several contacts have the CUIT %(cuit)s (%(names)s); the vendor was left empty.",
                            cuit=valid_cuit,
                            names=", ".join(candidates.mapped("display_name")),
                        ),
                    )
                )
                return candidates.browse()

        if name:
            candidates = self._vendors_by_name(env, name)
            if valid_cuit:
                # A contact with another CUIT is another company, whatever its name.
                candidates = candidates.filtered(
                    lambda p: checks.normalize_cuit(p.vat or p.l10n_ar_afip_id_value) in (None, "", valid_cuit)
                )
            if len(candidates) == 1:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "The vendor %(vendor)s was found by its name (%(name)s), not by its CUIT; check it.",
                            vendor=candidates.display_name,
                            name=name,
                        ),
                    )
                )
                return candidates
            if len(candidates) > 1:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "Several contacts match the vendor name %(name)s (%(names)s); the vendor was left empty.",
                            name=name,
                            names=", ".join(candidates[:5].mapped("display_name")),
                        ),
                    )
                )
                return candidates.browse()

        if valid_cuit or (foreign and name):
            return self._create_vendor(env, data, valid_cuit, foreign, warnings)

        if cuit:
            message = self.env._(
                "The vendor CUIT %(cuit)s (%(name)s) is not valid and no contact matches its name; "
                "set the vendor manually.",
                cuit=cuit,
                name=name,
            )
        else:
            message = self.env._(
                "The invoice shows no vendor CUIT (%s); set the vendor manually.",
                name or self.env._("unknown vendor"),
            )
        warnings.append((REVIEW, message))
        return env["res.partner"]

    @api.model
    def _vendors_by_cuit(self, env, cuit):
        formatted = "%s-%s-%s" % (cuit[:2], cuit[2:10], cuit[10:])
        partners = env["res.partner"].search([("vat", "in", [cuit, formatted, "AR" + cuit])])
        # A person's CUIL (same number as their CUIT) is kept apart from the VAT, in a field without search.
        query = partners._search([])
        query.add_where(SQL("%s ->> 'AR_CUIL' = %s", query.table.additional_identifiers, cuit))
        return (partners | partners.browse(query)).commercial_partner_id

    @api.model
    def _vendors_by_name(self, env, name):
        key = normalize_company_name(name)
        if not key:
            return env["res.partner"]
        longest = max(key.split(), key=len)
        partners = env["res.partner"].search([("name", "ilike", longest)], limit=MAX_NAME_CANDIDATES)
        commercial = partners.commercial_partner_id
        return commercial.filtered(lambda p: normalize_company_name(p.name) == key)

    def _create_vendor(self, env, data, cuit, foreign, warnings):
        """Create the vendor from the invoice, then complete it from the tax registry.

        The caller runs this before the bill, in its own savepoint, so the vendor
        survives a failure of the bill.
        """
        issuer = data["issuer"]
        name = (issuer.get("name") or "").strip() or cuit
        vals = {
            "name": name,
            "is_company": True,
            "supplier_rank": 1,
            "street": issuer.get("address") or False,
        }
        responsibility_xmlid = RESPONSIBILITY_XMLIDS.get(issuer.get("vat_condition"))
        responsibility = responsibility_xmlid and self.env.ref(responsibility_xmlid, raise_if_not_found=False)
        if responsibility:
            vals["l10n_ar_afip_responsibility_type_id"] = responsibility.id
        if foreign:
            country_code = (issuer.get("country_code") or "").upper()
            country = env["res.country"].search([("code", "=", country_code)], limit=1) if country_code else False
            vals["country_id"] = country.id if country else False
            if not cuit and issuer.get("foreign_tax_id"):
                vals["vat"] = issuer["foreign_tax_id"]
        else:
            vals["country_id"] = self.env.ref("base.ar").id
        if cuit:
            vals["vat"] = cuit

        # A foreign tax id is kept as printed: Odoo would check it against the format of its country.
        partners = env["res.partner"].with_context(no_vat_validation=not cuit)
        try:
            with self.env.cr.savepoint():
                partner = partners.create(vals)
        except AccessError:
            self.env.invalidate_all()
            warnings.append(
                (
                    REVIEW,
                    self.env._(
                        "The vendor %(name)s (CUIT %(cuit)s) does not exist and you are not allowed to create "
                        "contacts; create it and set it on the bill.",
                        name=name,
                        cuit=cuit or "-",
                    ),
                )
            )
            return env["res.partner"]
        except (ValidationError, UserError) as exc:
            self.env.invalidate_all()
            if cuit or not vals.get("vat"):
                raise
            # A foreign tax id rejected by the VAT check: create the vendor without it.
            _logger.info("AI import: foreign tax id rejected for a new vendor: %s", exc)
            vals.pop("vat")
            with self.env.cr.savepoint():
                partner = partners.create(vals)

        partner = env["res.partner"].browse(partner.id)
        completed, registry_error = partner._ai_import_complete_from_registry()
        partner.message_post(
            body=Markup("%s %s") % (self.env._("Created by the AI vendor bill import, batch"), self.batch_id._get_html_link()),
            subtype_xmlid="mail.mt_note",
        )
        if completed:
            warnings.append(
                (
                    INFO,
                    self.env._("New vendor %s created and completed with the ARCA tax registry.", partner.display_name),
                )
            )
        else:
            text = self.env._(
                "New vendor %s created with the data printed on the invoice; check its name, address and "
                "VAT condition.",
                partner.display_name,
            )
            if registry_error:
                text = "%s %s" % (text, registry_error)
            warnings.append((REVIEW, text))
        return partner
