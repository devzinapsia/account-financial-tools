import collections
import hashlib
import os
import re
import unicodedata

from markupsafe import Markup

from odoo import fields, models
from odoo.addons.base_import.models.base_import import (
    DATE_FORMATS,
    FIELDS_RECURSION_LIMIT,
    TIME_PATTERNS,
    _SEPARATORS,
    check_patterns,
    to_re,
)
from odoo.tools.misc import format_date

from ..tools.ar_id_extraction import extract_cuit

# base_import's own date-format auto-detection (_try_match_date_time) tries
# every combination of day/month/year order and separator against the
# preview rows, in a fixed order where every month-first pattern
# ('%m-%d-%Y', US-style) comes before its day-first equivalent
# ('%d-%m-%Y') - see base_import.models.base_import._PATTERN_BASELINE. When
# a column's preview sample happens to be genuinely ambiguous (every day
# value in it is 12 or below - not unlikely on a short statement, or one
# that only spans less than half a month), BOTH patterns match every row
# and the first one in that fixed order silently wins: the whole file gets
# imported with day and month swapped, with no error at all, since a
# wrong-but-valid date is still a valid date. Confirmed against a real
# BBVA export where every row fell in this exact window (all dates from
# the 2nd/3rd of the month) - 02-09-2026 (2 September) was silently
# imported as 9 February. Every bank statement this module exists for is
# Argentine, i.e. always day-first - reordering the same candidate list so
# every day-first pattern is tried before its month-first equivalent fixes
# this for the genuinely ambiguous case, without changing anything for a
# column that isn't ambiguous (a day value above 12 anywhere in the
# preview already rules out the month-first pattern on its own, same as
# before).
_AR_DAY_FIRST_DATE_PATTERNS = [
    sep.join(fmt)
    for sep in _SEPARATORS
    for fmt in DATE_FORMATS
    if fmt[0] == '%d'
] + [
    sep.join(fmt)
    for sep in _SEPARATORS
    for fmt in DATE_FORMATS
    if fmt[0] != '%d'
]

# Virtual field offered in the mapping UI (alongside the native 'balance',
# 'debit', 'credit' synthetic fields added by account_bank_statement_import_csv)
# for the bank's free-text legend column, from which we extract a CUIT and
# resolve it to a partner - see res.partner._find_unique_partner_by_cuit().
_AR_IDENTIFICATION_FIELD = 'x_ar_partner_identification'

# Some banks (e.g. BBVA) don't have a separate legend/description column at
# all - the one column that doubles as the transaction's own label
# ("Concepto") is ALSO the only place the CUIT ever shows up. The field
# above can't handle that: mapping a column to it replaces the column
# outright with the resolved partner_id, discarding the original text - so
# the label is lost entirely for those banks. This second virtual field
# does both at once: the column becomes payment_ref (Label), unchanged,
# while the exact same text also feeds the CUIT match.
_AR_LABEL_AND_IDENTIFICATION_FIELD = 'x_ar_label_and_partner_identification'

# A real import with hundreds of duplicate rows would otherwise post a
# chatter message with an equally huge table - capped for readability, with
# a note for the remainder instead of silently dropping them.
_CHATTER_TABLE_ROW_LIMIT = 50

# Row shape heuristics used to find where the real header row starts in
# files that have leading metadata/title rows before it (e.g. BBVA exports).
_HEADER_DATE_KEYWORDS = ('fecha',)
_HEADER_OTHER_KEYWORDS = (
    'importe', 'saldo', 'debito', 'credito', 'concepto', 'descripcion',
    'detalle', 'comprobante',
)
_HEADER_DETECTION_MAX_LOOKAHEAD = 20

# Some banks' "Excel" download is really plain text with a spreadsheet name
# (e.g. Santander Río's "descargaUltimosMovimientos.xls": tab-separated,
# Windows-1252 text). base_import trusts the extension/mimetype and fails
# with "Unable to read file ... as 'xls'".
_SPREADSHEET_EXTENSIONS = ('.xls', '.xlsx', '.ods')
_SPREADSHEET_MIMETYPES = (
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.oasis.opendocument.spreadsheet',
)
_TEXT_STATEMENT_SEPARATOR_CANDIDATES = ('\t', ';', ',', '|')
# OLE2 compound file (real .xls) and ZIP container (.xlsx/.ods).
_BINARY_SPREADSHEET_SIGNATURES = (b'\xd0\xcf\x11\xe0', b'PK\x03\x04')

# A separator followed by exactly one or two digits at the end of an amount
# can only be a decimal separator: digit grouping always comes in threes.
_TRAILING_DECIMALS_RE = re.compile(r'^[^.,]*\d([.,])\d{1,2}\)?$')

# Format options worth remembering per journal - the ones base_import.mapping
# itself never persists at all (it only remembers column->field pairs, and
# only globally by res_model, not per journal - see docstring on
# _get_mapping_suggestions below).
_PROFILE_OPTION_KEYS = (
    'encoding', 'separator', 'quoting', 'sheet',
    'date_format', 'datetime_format',
    'float_thousand_separator', 'float_decimal_separator',
    'bank_stmt_force_duplicate_lines',
)


def _normalize_header_cell(value):
    text = str(value or '')
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    return text.strip().lower()


def _is_blank_cell(cell):
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _count_filled_cells(row):
    return sum(1 for cell in row if not _is_blank_cell(cell))


def _amount_separator_chars(value):
    """Non-numeric characters of an amount, ignoring signs, parentheses,
    currency symbols and spaces (e.g. '$ -30.026,71' -> ['.', ','])."""
    return [
        char for char in value
        if char not in '()-+' and not char.isspace()
        and unicodedata.category(char) not in ('Nd', 'Sc')
    ]


def _infer_column_float_separators(values):
    """Return (thousand_separator, decimal_separator) for a whole column, or
    None when its values give no evidence.

    base_import only infers separators value by value, and only when a
    single value carries both of them ('108.249,07'); every other value
    falls back to the import screen's options (',' thousands, '.' decimal by
    default). On an Argentine export ('$ -1,42', '(640,67)') that silently
    turns 1,42 into 142. A bank statement column always uses one format, so
    any value that proves it settles it for the whole column.
    """
    trailing_decimal = set()
    for value in values:
        value = (value or '').strip()
        if not value:
            continue
        separators = _amount_separator_chars(value)
        counts = collections.Counter(separators)
        if len(counts) == 2 and counts[separators[-1]] == 1:
            decimal = separators[-1]
            thousand = next(char for char in counts if char != decimal)
            return thousand, decimal
        match = _TRAILING_DECIMALS_RE.match(value.replace(' ', ''))
        if len(counts) == 1 and counts[separators[0]] == 1 and match:
            trailing_decimal.add(match.group(1))
    if len(trailing_decimal) == 1:
        decimal = trailing_decimal.pop()
        return ('.' if decimal == ',' else ','), decimal
    return None


def _normalize_mapping_key(value):
    """The saved profile's mapping must be looked up/stored under a key
    that matches regardless of who is calling: base_import's own JS sends
    `columns` to execute_import() already trimmed and lowercased (see
    BaseImportModel.executeImport(), `e.name.trim().toLowerCase()`), while
    _get_mapping_suggestions() is called with `headers` taken verbatim
    from the file's own first row (parse_preview(), `headers =
    preview.pop(0)`) - untouched case and whitespace. Without normalizing
    both sides the same way, a header like "Origen" saved as explicitly
    unmapped is stored under 'origen' but looked up under 'Origen' and
    never matches, so the saved choice silently never applies - it only
    looked like it worked for other columns whose native fuzzy-match
    guess happened to agree with the saved mapping anyway.
    """
    return str(value or '').strip().lower()


class Base_ImportImport(models.TransientModel):
    _inherit = 'base_import.import'

    # 3.1 - persists the journal across every RPC this wizard receives,
    # not just the one that creates it. base_import's own JS
    # (import_model.js) calls orm.call("base_import.import", "parse_preview",
    # [this.id, this.formattedImportOptions]) with NO context argument at
    # all - unlike execute_import(), which does pass one. Every mapping
    # suggestion the user sees while filling out the wizard is computed by
    # parse_preview() -> _get_mapping_suggestions(), so
    # self.env.context.get('default_journal_id') is always empty at the
    # exact point this module needs it, even though the wizard *was*
    # created with that context (default_journal_id only seeds a field's
    # default value at create() time - it doesn't get "remembered" by the
    # context of unrelated, later RPCs on the same record). A plain field,
    # by contrast, is read from the database regardless of what context
    # the current request happens to carry.
    bank_stmt_journal_id = fields.Many2one(
        'account.journal',
        default=lambda self: self.env.context.get('default_journal_id'),
    )

    def _t(self, source, **kwargs):
        """Translate using the current user's own saved language
        preference (res.users.lang), not whatever 'lang' happens to be in
        this environment's context.

        base_import's own JS calls execute_import() via orm.silent (see
        @base_import/import_model.js _callImport) instead of a plain
        orm.call() - unlike the latter, it does not forward the session's
        user_context, so self.env.context['lang'] is empty for this
        specific RPC regardless of the user's language setting, and
        self.env._() renders in English no matter what. Forcing 'lang'
        from the user's own field (a plain read, unaffected by the
        request's context) sidesteps that entirely.
        """
        return self.with_context(lang=self.env.user.lang).env._(source, **kwargs)

    # -------------------------------------------------------------------
    # 3.5/3.6/3.7 - CUIT/DNI virtual mapping field
    # -------------------------------------------------------------------
    def get_fields_tree(self, model, depth=FIELDS_RECURSION_LIMIT):
        fields_list = super().get_fields_tree(model, depth=depth)
        # account.bank.statement.line is unified with account.move (delegation
        # inheritance since v17), which carries its own one2many field back to
        # account.bank.statement.line (`statement_line_ids`, "Estados de
        # cuenta"). base_import's own recursion into one2many fields therefore
        # calls get_fields_tree('account.bank.statement.line', ...) AGAIN on
        # itself at a smaller depth - without this guard, these two virtual
        # fields would get appended on every one of those self-recursive
        # calls too, surfacing as a confusing, non-functional duplicate nested
        # under "Estados de cuenta /" in the mapping picker (selecting it
        # would target `statement_line_ids/<field>`, a reverse relation with
        # no rows yet on a fresh import - not the column being mapped).
        # depth == FIELDS_RECURSION_LIMIT only on the one true top-level call
        # (see base_import.base_import.get_fields_tree's own
        # self.get_fields_tree(self.res_model), called with no depth
        # argument); every recursive call passes depth - 1.
        if model == 'account.bank.statement.line' and depth == FIELDS_RECURSION_LIMIT and self.env.context.get('bank_stmt_import'):
            fields_list.append({
                'id': _AR_IDENTIFICATION_FIELD,
                'name': _AR_IDENTIFICATION_FIELD,
                'string': self._t("Contact (CUIT in free-text legend)"),
                'required': False,
                'translate': False,
                'fields': [],
                'type': 'char',
                'model_name': model,
            })
            fields_list.append({
                'id': _AR_LABEL_AND_IDENTIFICATION_FIELD,
                'name': _AR_LABEL_AND_IDENTIFICATION_FIELD,
                'string': self._t("Label + Contact (CUIT in free-text legend)"),
                'required': False,
                'translate': False,
                'fields': [],
                'type': 'char',
                'model_name': model,
            })
        return fields_list

    # -------------------------------------------------------------------
    # 3.9 - detect and drop leading junk rows / blank rows before the header
    # -------------------------------------------------------------------
    def _read_file(self, options):
        if self.res_model == 'account.bank.statement.line' and self._is_text_file_with_spreadsheet_name():
            file_length, data_rows = self._read_text_statement_file(options)
        else:
            file_length, data_rows = super()._read_file(options)
        if self.res_model != 'account.bank.statement.line' or not options.get('has_headers'):
            return file_length, data_rows

        data_rows = [row for row in data_rows if any(not _is_blank_cell(cell) for cell in row)]
        header_row_index = self._detect_bank_statement_header_row(data_rows)
        if header_row_index:
            data_rows = data_rows[header_row_index:]
        # Rows below the header with a single filled cell are never a
        # movement (that needs at least a date and an amount): they are the
        # bank's own footer, e.g. the download timestamp Santander Río adds
        # in the date column ("07/09/2026 14:33:08"), which otherwise breaks
        # account_bank_statement_import_csv's "rows must be sorted by date"
        # check, or gets imported as an empty movement.
        if data_rows:
            data_rows = data_rows[:1] + [row for row in data_rows[1:] if _count_filled_cells(row) > 1]
            # base_import fails on a row longer than the header (a trailing
            # separator, for instance): the extra cells have no title.
            data_rows = [row[:len(data_rows[0])] for row in data_rows]
        return len(data_rows), data_rows

    def _is_text_file_with_spreadsheet_name(self):
        """True for a plain-text file that claims to be a spreadsheet by its
        name or mimetype (see _SPREADSHEET_EXTENSIONS)."""
        if not self.file:
            return False
        extension = os.path.splitext(self.file_name or '')[1].lower()
        if extension not in _SPREADSHEET_EXTENSIONS and self.file_type not in _SPREADSHEET_MIMETYPES:
            return False
        # By signature, not guess_mimetype(): that one answers
        # 'application/octet-stream' for Windows-1252 text like Santander's.
        if self.file.content.startswith(_BINARY_SPREADSHEET_SIGNATURES):
            return False
        return b'\x00' not in self.file.content[:4096]

    def _read_text_statement_file(self, options):
        """Read a text file disguised as a spreadsheet as CSV. base_import's
        own separator guess needs every line to have the same number of
        columns, which a bank export with title lines above the header never
        has - so the separator is picked here from the line with the most
        occurrences of each candidate instead. Not left to the import
        screen's own separator option either: it isn't even shown for a
        file named .xls, so whatever value it carries was never chosen by
        the user for this file."""
        text = self.file.content.decode('latin-1')
        best_count, separator = 0, ','
        for candidate in _TEXT_STATEMENT_SEPARATOR_CANDIDATES:
            count = max((line.count(candidate) for line in text.splitlines()), default=0)
            if count > best_count:
                best_count, separator = count, candidate
        options['separator'] = separator
        options.setdefault('quoting', '"')
        return self._read_csv(options)

    def _detect_bank_statement_header_row(self, data_rows):
        """Return the index of the first row that looks like the real
        column-title row of a bank statement export, so that leading
        metadata/title/blank rows (e.g. account/period info on BBVA
        exports) are discarded automatically. Falls back to 0 (no rows
        discarded) when nothing in the lookahead window looks like a
        header - i.e. it never makes an already-correct file worse.
        """
        for index, row in enumerate(data_rows[:_HEADER_DETECTION_MAX_LOOKAHEAD]):
            normalized_cells = [_normalize_header_cell(cell) for cell in row]
            has_date_kw = any(
                keyword in cell for cell in normalized_cells for keyword in _HEADER_DATE_KEYWORDS
            )
            has_other_kw = any(
                keyword in cell for cell in normalized_cells for keyword in _HEADER_OTHER_KEYWORDS
            )
            if has_date_kw and has_other_kw:
                return index
        return 0

    # -------------------------------------------------------------------
    # Bug fix: '1,42' read as 142 (see _infer_column_float_separators)
    # -------------------------------------------------------------------
    def _parse_float_from_data(self, data, index, name, options):
        # EXTENDS base_import
        if self.res_model == 'account.bank.statement.line' and options.get('bank_stmt_import'):
            separators = _infer_column_float_separators(
                line[index] for line in data if isinstance(line[index], str)
            )
            if separators:
                # A copy: the inferred format is this column's own, not a
                # file-wide choice to remember for the next column/import.
                options = dict(
                    options,
                    float_thousand_separator=separators[0],
                    float_decimal_separator=separators[1],
                )
        return super()._parse_float_from_data(data, index, name, options)

    # -------------------------------------------------------------------
    # Bug fix: day/month swapped when auto-detecting an ambiguous date
    # column (see _AR_DAY_FIRST_DATE_PATTERNS above for the full story)
    # -------------------------------------------------------------------
    def _try_match_date_time(self, preview_values, options):
        # EXTENDS base_import
        if not options.get('bank_stmt_import') or options.get('date_format'):
            return super()._try_match_date_time(preview_values, options)

        date_patterns = []
        user_date_format = self.env['res.lang']._get_data(code=self.env.user.lang).date_format
        if user_date_format:
            try:
                to_re(user_date_format)
                date_patterns.append(user_date_format)
            except KeyError:
                pass
        date_patterns.extend(_AR_DAY_FIRST_DATE_PATTERNS)
        match = check_patterns(date_patterns, preview_values)
        if match:
            options['date_format'] = match
            return ['date', 'datetime']

        datetime_patterns = [options['datetime_format']] if options.get('datetime_format') else []
        datetime_patterns.extend(
            "%s %s" % (d, t)
            for d in date_patterns
            for t in TIME_PATTERNS
        )
        match = check_patterns(datetime_patterns, preview_values)
        if match:
            options['datetime_format'] = match
            return ['datetime']

        return []

    # -------------------------------------------------------------------
    # 3.1 - per-journal mapping persistence
    #
    # base_import.mapping (native) only remembers column_name -> field_name
    # pairs, globally by res_model - not scoped by journal at all. Since
    # 'account.bank.statement.line' is shared by every bank, two journals
    # whose export happens to use the same header text for different
    # meanings silently stomp each other's saved mapping. This is the
    # actual root cause behind "sometimes Odoo forgets the mapping for a
    # given journal" - format options (encoding, separator, ...) are
    # already reliably auto-detected from the file on every import and are
    # not the issue.
    # -------------------------------------------------------------------
    def _get_bank_stmt_import_journal(self):
        if self.res_model != 'account.bank.statement.line':
            return self.env['account.journal']
        if self.bank_stmt_journal_id:
            return self.bank_stmt_journal_id
        # Fallback for a wizard created before this field existed, or
        # created directly with the context set (as every test in this
        # module does) rather than through the real create() + field
        # default path.
        journal_id = self.env.context.get('default_journal_id')
        return self.env['account.journal'].browse(journal_id) if journal_id else self.env['account.journal']

    def parse_preview(self, options, count=10):
        # EXTENDS base_import - only for the one flag the import screen's
        # own sidepanel checkbox needs prefilled from the saved profile
        # (static/src/xml/force_duplicate_lines_option.xml): the checkbox
        # doesn't exist client-side (and so isn't in `options` at all) until
        # BaseImportModel.setOption() lazily creates it on first toggle -
        # only inject the remembered value while that hasn't happened yet,
        # so a value the user already changed in this session is never
        # silently overwritten by an older saved one.
        journal = self._get_bank_stmt_import_journal()
        if journal and 'bank_stmt_force_duplicate_lines' not in options:
            saved_options = (journal.bank_statement_import_profile or {}).get('options') or {}
            if 'bank_stmt_force_duplicate_lines' in saved_options:
                options['bank_stmt_force_duplicate_lines'] = saved_options['bank_stmt_force_duplicate_lines']
        return super().parse_preview(options, count=count)

    def _get_mapping_suggestions(self, headers, header_types, fields_tree):
        suggestions = super()._get_mapping_suggestions(headers, header_types, fields_tree)
        journal = self._get_bank_stmt_import_journal()
        saved_mapping = (journal.bank_statement_import_profile or {}).get('mapping') if journal else None
        if not saved_mapping:
            return suggestions
        # Iterate over every header in the current file, not just the keys
        # base_import's own _deduplicate_mapping_suggestions() left standing:
        # that method does `del mapping_suggestions[header]` (not just clears
        # the value) for every column that lost a same-field conflict to
        # another column with a better native match - e.g. "Descripción"
        # natively matching payment_ref with distance 0 makes it win over
        # "Leyendas Adicionales 1" even when the saved profile says the
        # latter should map there, deleting that column's key entirely
        # before this method ever got a chance to restore it. Rebuilding the
        # key ourselves for every header sidesteps that: it doesn't matter
        # whether the native dedup already discarded it.
        for index, header in enumerate(headers):
            normalized_header = _normalize_mapping_key(header)
            if normalized_header not in saved_mapping:
                continue
            field_name = saved_mapping[normalized_header]
            key = (index, header)
            if field_name:
                suggestions[key] = {'field_path': [field_name], 'distance': 0}
            else:
                # 'in' (not truthiness) above: a header explicitly saved with
                # a False value means the user deliberately left that column
                # unmapped last time - that must be remembered too, not just
                # overridden when it *was* mapped to something. Without this,
                # a column intentionally left blank silently fell back to
                # whatever the native fuzzy-match guessed next time, since
                # there was no way to tell "never saved" apart from "saved as
                # no mapping".
                suggestions.pop(key, None)
        return suggestions

    # -------------------------------------------------------------------
    # 3.3, 3.4, 3.5/3.6/3.7 - hash, duplicate lines, CUIT->partner
    # -------------------------------------------------------------------
    def _parse_import_data(self, data, import_fields, options):
        # EXTENDS account_bank_statement_import_csv
        data = super()._parse_import_data(data, import_fields, options)
        if not options.get('bank_stmt_import'):
            return data

        # Odoo's own JS splits a large file into several execute_import()
        # calls on this same wizard, one per row-range ('skip' growing each
        # time) - every one of those calls still hashes the exact same
        # self.file (the whole original upload, not a per-batch slice), so
        # only the FIRST batch (skip 0, or no batching at all) may claim the
        # hash: each batch creates its own account.bank.statement, and
        # letting every batch past the first set the same hash would collide
        # with the one the first batch's statement already holds, rejecting
        # the rest of the very same import as a duplicate of itself (see
        # models/account_bank_statement.py's create()). The first statement
        # alone is enough to keep blocking a genuine full-file re-import
        # later, since that re-import's own first batch starts at skip 0 too.
        if self.file:
            statement_vals = options.setdefault('statement_vals', {})
            file_hash = hashlib.sha256(self.file.content).hexdigest()
            # import_batch_group_hash: set on every batch (see its own
            # docstring in models/account_bank_statement.py for why this
            # can't reuse import_file_hash itself).
            statement_vals['import_batch_group_hash'] = file_hash
            if not options.get('skip'):
                statement_vals['import_file_hash'] = file_hash

        data = self._resolve_ar_partner_identification(data, import_fields, options)
        data = self._resolve_ar_label_and_partner_identification(data, import_fields, options)
        data = self._filter_out_duplicate_lines(data, import_fields, options)
        return data

    def _get_cuit_partner_map(self, options):
        """Memoized on `options` (mutated in place, same object the whole
        way through this wizard's own call chain - see the comment on
        _filter_out_duplicate_lines's own 'options' usage below for why
        `options`, not `self`, carries state here) so that a file mapping
        BOTH CUIT fields at once (not a supported combination, but nothing
        stops the mapping screen from doing it) still only pays for one
        full partner scan, not two - built by whichever of the two
        CUIT-resolution methods below runs first.
        """
        if '_cuit_partner_map' not in options:
            options['_cuit_partner_map'] = self.env['res.partner']._build_cuit_to_partner_map()
        return options['_cuit_partner_map']

    def _resolve_ar_partner_identification(self, data, import_fields, options):
        if _AR_IDENTIFICATION_FIELD not in import_fields:
            return data
        legend_index = import_fields.index(_AR_IDENTIFICATION_FIELD)

        if 'partner_id' in import_fields or 'partner_id/.id' in import_fields:
            # The user explicitly mapped a partner column too: don't override
            # their explicit choice with our own CUIT-based guess.
            import_fields.pop(legend_index)
            for row in data:
                row.pop(legend_index)
            return data

        empty_partner = self.env['res.partner'].browse()
        cuit_partner_map = self._get_cuit_partner_map(options)
        import_fields[legend_index] = 'partner_id/.id'
        for row in data:
            cuit = extract_cuit(row[legend_index])
            partner = cuit_partner_map.get(cuit, empty_partner) if cuit else empty_partner
            row[legend_index] = partner.id or False
        return data

    def _resolve_ar_label_and_partner_identification(self, data, import_fields, options):
        """Same CUIT resolution as _resolve_ar_partner_identification, but
        for banks (e.g. BBVA) that don't have a separate legend column at
        all - the one column that IS the transaction's own label
        ("Concepto") is also the only place the CUIT shows up. Mapping that
        column to the plain CUIT field above would discard the label text
        entirely (it gets replaced by the resolved partner_id); this field
        keeps the text as payment_ref AND feeds the same text into the CUIT
        match, instead of one replacing the other.

        Not meant to be combined with _AR_IDENTIFICATION_FIELD on another
        column of the same file: both would independently try to append
        their own 'partner_id/.id' destination, and having two columns
        mapped to the same Many2one target is not a supported/tested
        combination - an edge case no real bank export has needed so far.
        """
        if _AR_LABEL_AND_IDENTIFICATION_FIELD not in import_fields:
            return data
        legend_index = import_fields.index(_AR_LABEL_AND_IDENTIFICATION_FIELD)
        # Unlike the plain CUIT field, this one always keeps the column as
        # the label - even when the user also mapped an explicit partner
        # column, that only skips the CUIT-based guess below, same as
        # _resolve_ar_partner_identification does in that case.
        import_fields[legend_index] = 'payment_ref'

        if 'partner_id' in import_fields or 'partner_id/.id' in import_fields:
            return data

        empty_partner = self.env['res.partner'].browse()
        cuit_partner_map = self._get_cuit_partner_map(options)
        import_fields.append('partner_id/.id')
        for row in data:
            cuit = extract_cuit(row[legend_index])
            partner = cuit_partner_map.get(cuit, empty_partner) if cuit else empty_partner
            row.append(partner.id or False)
        return data

    def _filter_out_duplicate_lines(self, data, import_fields, options):
        """3.4: skip (by default) rows that look like a movement already
        present for this journal - same date and amount - regardless of
        which statement or reconciliation state that existing line has. This
        intentionally does not offer a per-row checkbox in the preview grid
        (that would require rebuilding base_import's preview table
        component); instead duplicates are excluded automatically and
        reported as a warning. Pass options['bank_stmt_force_duplicate_lines']
        = True to disable this check entirely for one import.

        Each existing line can only account for ONE row of the file: two
        identical bank fees on the same day in the file against a single one
        already imported means one of them is new. That is also what makes a
        file that starts in the middle of an already-imported day work: the
        rows already there are skipped, the rest of the day comes in.

        The contact is NOT part of the match, only a tie-breaker when the
        same date+amount has several candidates (same contact first, then
        lines with no contact, then any other). It used to be a hard
        condition whenever the row had resolved one from its CUIT, and that
        let real duplicates through in bulk: the contact of an existing line
        is whatever the user left on it while reconciling (often set, or
        changed, long after the import), and the CUIT found in a bank legend
        is not always the counterpart's either (a bank fee row can carry the
        CUIT of the transfer it charges for). Re-importing an already loaded
        month of a real Galicia export let 15 of its 285 rows through as new
        lines that way.

        Deliberately excludes lines from an earlier BATCH of this very same
        import (see import_batch_group_hash) from the "existing" side of the
        comparison: Odoo's own JS splits a file past its row-count limit
        into several execute_import() calls on this wizard, each creating
        its own statement, so by the time batch 2 runs, batch 1's rows are
        already committed - without this exclusion, any row that merely
        happens to share date+amount with one of batch 1's own rows (common
        on a real statement full of recurring round amounts - bank fees,
        standard transfers) gets flagged as a false duplicate, in bulk, on
        every batch past the first. Those rows were never "pre-existing" -
        they're the same file's own data, split only by Odoo's import
        mechanics, not a second, separate import of an overlapping period.

        Fetches every candidate existing line in a single query, scoped to
        the dates actually present in this batch, instead of one
        ``search()`` per row.
        """
        if options.get('bank_stmt_force_duplicate_lines'):
            return data
        journal = self._get_bank_stmt_import_journal()
        if not journal or 'date' not in import_fields or 'amount' not in import_fields:
            return data
        own_batch_group_hash = options.get('statement_vals', {}).get('import_batch_group_hash')

        date_index = import_fields.index('date')
        amount_index = import_fields.index('amount')
        partner_index = import_fields.index('partner_id/.id') if 'partner_id/.id' in import_fields else None
        payment_ref_index = import_fields.index('payment_ref') if 'payment_ref' in import_fields else None

        StatementLine = self.env['account.bank.statement.line']
        Partner = self.env['res.partner']
        precision = journal.currency_id.decimal_places if journal.currency_id else journal.company_id.currency_id.decimal_places

        # Parse every row's date/amount up front (a row with an unparseable
        # value just never matches, it never blocks the import). Keyed by a
        # real date object, not the raw string out of the row (kept only for
        # the duplicate_details report below): line.date from the ORM is a
        # date object, and comparing it against a string would never match.
        parsed = []
        dates_present = set()
        for row in data:
            try:
                date_value = row[date_index]
                date_key = fields.Date.to_date(date_value)
                amount_value = round(float(row[amount_index] or 0.0), precision)
            except (TypeError, ValueError):
                parsed.append(None)
                continue
            parsed.append((date_value, date_key, amount_value))
            dates_present.add(date_key)

        # (date, amount) -> existing lines not yet claimed by a row of this file
        available = collections.defaultdict(list)
        if dates_present:
            domain = [
                ('journal_id', '=', journal.id),
                ('date', 'in', list(dates_present)),
            ]
            if own_batch_group_hash:
                domain.append(('statement_id.import_batch_group_hash', '!=', own_batch_group_hash))
            for line in StatementLine.search(domain, order='id'):
                available[(line.date, round(line.amount, precision))].append(line)

        kept_rows = []
        duplicate_details = []
        for row, parsed_values in zip(data, parsed):
            match = None
            if parsed_values is not None:
                date_value, date_key, amount_value = parsed_values
                candidates = available.get((date_key, amount_value))
                if candidates:
                    row_partner_id = row[partner_index] if partner_index is not None else False
                    match = min(candidates, key=lambda line, partner_id=row_partner_id: (
                        0 if partner_id and line.partner_id.id == partner_id else 1 if not line.partner_id else 2
                    ))
                    candidates.remove(match)
            if match:
                partner_name = False
                if partner_index is not None and row[partner_index]:
                    partner_name = Partner.browse(row[partner_index]).display_name
                duplicate_details.append({
                    'date': date_value,
                    'amount': amount_value,
                    'payment_ref': row[payment_ref_index] if payment_ref_index is not None else False,
                    'partner_name': partner_name,
                    'existing_line': match,
                })
                continue
            kept_rows.append(row)

        if duplicate_details:
            # Stashed on `options` (mutated in place, same dict object all
            # the way through the call chain) rather than on `self`:
            # account_bank_statement_import_csv's execute_import() calls
            # super() on self.with_context(...), a *different* recordset
            # object than the one this method runs on, so anything stored
            # on `self` here would never be visible to execute_import()'s
            # own `self` afterwards.
            options['_bank_stmt_duplicate_lines_detail'] = duplicate_details
        return kept_rows

    # -------------------------------------------------------------------
    # 3.1 (save), 3.2, 3.7 (to_check tail)
    # -------------------------------------------------------------------
    def execute_import(self, fields, columns, options, dryrun=False):
        # Captured before calling super(): account_bank_statement_import_csv
        # unconditionally creates a new account.bank.statement after import
        # (even with an empty line_ids, e.g. when every row was filtered out
        # as a probable duplicate) - this id boundary lets us find and clean
        # up that specific statement afterwards without guessing by name.
        last_statement_id = self.env['account.bank.statement'].search([], order='id desc', limit=1).id or 0

        res = super().execute_import(fields, columns, options, dryrun=dryrun)

        duplicate_details = options.get('_bank_stmt_duplicate_lines_detail') or []
        if duplicate_details and dryrun:
            # Not added to res['messages']: that channel is base_import's
            # own blocking-error pipeline (every entry is expected to carry
            # a 'rows': {'from', 'to'} pair, and adding anything to it makes
            # the wizard treat the whole import as failed - stopImport() and
            # a "danger" banner - which is not what a skipped-duplicate
            # notice should do). Relayed instead through this custom
            # 'bank_stmt_duplicate_warning' key, which
            # static/src/js/base_import_duplicate_warning.js picks up
            # client-side and shows in the same reliable, synchronous
            # message area base_import itself uses for "Everything seems
            # valid." - unlike a bus notification (tried first), this
            # appears immediately and isn't replayed later. Only shown on
            # "Probar" (dryrun): kept short on purpose - a per-row itemized
            # list (one line per duplicate) is unreadable once there are
            # more than a handful of rows (a real case had 42). The real
            # import instead posts the full detail as a proper table on the
            # resulting statement's chatter (below), once there's an actual
            # record to attach it to.
            res['bank_stmt_duplicate_warning'] = self._t(
                "%(count)s row(s) will not be imported: they match an "
                "existing statement line for this journal on the same "
                "date and amount (probable duplicate). Import to "
                "see the full list on the statement's chatter, or re-run "
                "with the duplicate-lines check disabled if you are sure "
                "they are not.",
                count=len(duplicate_details),
            )

        if dryrun or not options.get('bank_stmt_import'):
            return res

        # Save the column mapping the user just confirmed BEFORE checking
        # whether any row actually got imported: a real (non-dryrun) call
        # to execute_import() means the user already clicked "Importar"
        # with this exact mapping, regardless of whether every single row
        # then turned out to be a probable duplicate and got filtered out
        # below. Saving it only in the "at least one row imported" branch
        # meant that re-importing a file that fully overlaps with data
        # already in the journal (a common thing to do while testing, or
        # while re-importing the same statement) silently skipped saving
        # the profile entirely - so an explicit "leave this column
        # unmapped" choice was never remembered, and the native
        # suggestion for it (e.g. an exact field-label match) kept coming
        # back on every subsequent import, forever, since this method
        # never even got a chance to run.
        journal = self._get_bank_stmt_import_journal()
        self._save_bank_statement_import_profile(journal, columns, fields, options)

        if not res.get('ids'):
            # Every row was filtered out (e.g. all probable duplicates) or
            # the file had nothing to import: remove the empty statement
            # account_bank_statement_import_csv still created, instead of
            # leaving a useless zero-line statement behind.
            self.env['account.bank.statement'].search([
                ('id', '>', last_statement_id),
            ]).filtered(lambda s: not s.line_ids).unlink()
            # Without this, clicking "Importar" straight (skipping "Probar")
            # on a file that's entirely duplicates looks like nothing
            # happened at all - the wizard just closes with no feedback.
            if duplicate_details:
                res['bank_stmt_duplicate_warning'] = self._t(
                    "All %(count)s row(s) in the file match an existing "
                    "statement line for this journal on the same date "
                    "and amount (probable duplicates) - nothing "
                    "was imported.",
                    count=len(duplicate_details),
                )
            return res

        lines = self.env['account.bank.statement.line'].browse(res['ids'])
        statements = lines.statement_id

        self._attach_import_file(statements)
        # No blanket to-check flagging here on purpose: account_accountant's
        # own auto-reconcile step (_try_auto_reconcile_statement_lines) tries
        # several strategies during import - matching by exact amount, by
        # outstanding account entries, by payment reference, by reconcile
        # model - and most of them don't set a partner at all. A blanket
        # call here would have flagged every one of those as "to check" too,
        # not just the reconcile.model matches it was meant for. Each
        # mechanism handles its own flagging where it's actually reliable to
        # judge: account.reconcile.model's own override (below in this
        # module) already flags exactly the lines *it* reconciles, using the
        # same partner-based criterion: everything else keeps whatever
        # Odoo already gives it (reviewed by
        # default), since the CUIT-based partner match itself never
        # reconciles anything - it only sets partner_id for whichever of
        # these mechanisms picks it up afterward.
        if duplicate_details:
            self._post_rejected_rows_chatter_note(statements, duplicate_details)
            # base_import's own success notification ("N row(s) imported
            # successfully") already covers the imported count - repeating
            # it here just stacked a second, mostly-redundant toast on top
            # of the native one. This one only adds the part that native
            # doesn't mention: how many were skipped as duplicates.
            res['bank_stmt_duplicate_warning'] = self._t(
                "%(ignored)s row(s) were ignored as probable duplicates "
                "- see the statement's chatter for the full list.",
                ignored=len(duplicate_details),
            )
        return res

    def _post_rejected_rows_chatter_note(self, statements, duplicate_details):
        """At least one row was actually imported (real, non-dryrun import),
        but some rows were skipped as probable duplicates - leave a table of
        what was rejected on the resulting statement's chatter, so it's not
        just a toast the user might have missed.
        """
        # Markup("").join(...), not "".join(...): str.join() on an iterable
        # of Markup chunks silently degrades the result back to a plain str,
        # which then gets HTML-escaped all over again by the outer
        # Markup(...).format(rows=rows_html, ...) below - the <tr><td> tags
        # showed up as literal escaped text in the chatter instead of an
        # actual table.
        # lang_code passed explicitly (not left to the environment's context)
        # for the same reason as _t(): this call chain can be reached with
        # an empty/wrong 'lang' in context, which would silently fall back
        # to the ISO 'YYYY-MM-DD' default instead of the user's own locale
        # format (e.g. the dd/mm/yyyy shown everywhere else in the UI).
        lang_code = self.env.user.lang
        shown_details = duplicate_details[:_CHATTER_TABLE_ROW_LIMIT]
        remaining_count = len(duplicate_details) - len(shown_details)
        rows_html = Markup("").join(
            Markup(
                "<tr><td>{date}</td><td>{amount}</td><td>{payment_ref}</td><td>{partner}</td></tr>"
            ).format(
                date=format_date(self.env, detail['date'], lang_code=lang_code),
                amount=detail['amount'],
                payment_ref=detail['payment_ref'] or '',
                partner=detail['partner_name'] or '',
            )
            for detail in shown_details
        )
        more_note = Markup(
            "<p>{note}</p>"
        ).format(
            note=self._t("And %(count)s more row(s)...", count=remaining_count),
        ) if remaining_count else Markup("")
        body = Markup(
            "<p>{intro}</p>"
            "<table class=\"table table-sm\">"
            "<thead><tr><th>{col_date}</th><th>{col_amount}</th><th>{col_description}</th><th>{col_partner}</th></tr></thead>"
            "<tbody>{rows}</tbody>"
            "</table>"
            "{more_note}"
        ).format(
            intro=self._t(
                "%(count)s row(s) were not imported: they matched an existing "
                "statement line on the same date and amount "
                "(probable duplicate).",
                count=len(duplicate_details),
            ),
            col_date=self._t("Date"),
            col_amount=self._t("Amount"),
            col_description=self._t("Description"),
            col_partner=self._t("Contact"),
            rows=rows_html,
            more_note=more_note,
        )
        for statement in statements:
            statement.message_post(body=body)

    def _save_bank_statement_import_profile(self, journal, columns, fields, options):
        if not journal or not options.get('has_headers'):
            return
        # field_name or False (not just skipping falsy ones): a column the
        # user explicitly left unmapped ("Don't import") must be remembered
        # as such too, not merely omitted - see _get_mapping_suggestions,
        # which needs to tell "never saved" apart from "saved as no mapping"
        # to keep honoring that choice on the next import for this journal.
        mapping = {
            _normalize_mapping_key(column_name): field_name or False
            for column_name, field_name in zip(columns, fields)
            if column_name
        }
        if not mapping:
            return
        journal.bank_statement_import_profile = {
            'mapping': mapping,
            'options': {key: options[key] for key in _PROFILE_OPTION_KEYS if options.get(key)},
        }

    def _attach_import_file(self, statements):
        if not self.file:
            return
        for statement in statements:
            if statement.attachment_ids:
                continue
            self.env['ir.attachment'].create({
                'name': self.file_name or self._t("Bank statement import file"),
                'raw': self.file,
                'res_model': 'account.bank.statement',
                'res_id': statement.id,
            })
