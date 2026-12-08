#!/usr/bin/env python3
"""Compare AI providers on real vendor invoices (account_vendor_bill_ai_import, stage 0).

Runs the same sample invoices through Anthropic, OpenAI and Gemini with the
exact schema, prompt and HTTP adapters the Odoo module uses
(``account_vendor_bill_ai_import/ai_import_core``), and writes a markdown
report: time, tokens, estimated cost, fields that differ between providers,
failed checks (lines + taxes vs total, CUIT check digit...), and a conclusion
with cost per invoice, throughput and the cost of an 800-invoice batch.

No Odoo needed. Requirements: Python 3.10+, ``requests`` (``pypdf`` optional,
for exact page counts)::

    pip install requests pypdf

API keys are read from the environment only (ANTHROPIC_API_KEY,
OPENAI_API_KEY, GEMINI_API_KEY) and never written anywhere. A provider
without a key is skipped.

Real invoices and outputs stay out of git: samples in docs/samples/, results
in tools/output/ (both in .gitignore).

Optional expected values: next to ``factura.pdf`` put ``factura.expected.json``
with any of the keys of ``checks.summary_fields`` (e.g. {"issuer_vat":
"30111111118", "number": 1234, "total": 121000.0}); the report then scores
each provider against them.

Examples (use a Python that has ``requests``, e.g. Odoo's venv)::

    python3 tools/compare_providers.py --dry-run
    python3 tools/compare_providers.py --company-cuit 30-11111111-8
    python3 tools/compare_providers.py --providers anthropic,gemini --gemini-free-tier \\
        --extra-models anthropic=claude-sonnet-5-5,gemini=gemini-3.1-flash-lite
"""

import argparse
import concurrent.futures
import datetime
import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "account_vendor_bill_ai_import"))

from ai_import_core import checks, files, pricing, providers, schema  # noqa: E402
from ai_import_core.prompt import PROMPT_VERSION  # noqa: E402

KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
DEFAULT_SAMPLES = os.path.join(ROOT, "docs", "samples")
DEFAULT_OUTPUT = os.path.join(ROOT, "tools", "output")
# Rough token estimate for --dry-run: prompt + schema, per page, and output.
EST_PROMPT_TOKENS = 3500
EST_TOKENS_PER_PAGE = {"anthropic": 4000, "openai": 4000, "gemini": 1200}
EST_OUTPUT_TOKENS = 3000
BATCH_SIZE_FOR_ESTIMATE = 800
# Claude accepts images up to 10 MB once base64-encoded (about 7.5 MB raw);
# Gemini and OpenAI accept 50 MB files. Bigger phone photos should be resized.
LARGE_IMAGE_BYTES = 7_500_000


def parse_models(text):
    """'anthropic=claude-x,gemini=y' -> {'anthropic': ['claude-x'], 'gemini': ['y']}."""
    result = {}
    for item in filter(None, (text or "").split(",")):
        provider, _sep, model = item.partition("=")
        if not model:
            raise SystemExit("bad model spec %r, expected provider=model" % item)
        result.setdefault(provider.strip(), []).append(model.strip())
    return result


def collect_samples(folder, max_files=None):
    samples = []
    if not os.path.isdir(folder):
        raise SystemExit("samples folder not found: %s" % folder)
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or name.startswith(".") or name.endswith(".expected.json"):
            continue
        with open(path, "rb") as sample_file:
            data = sample_file.read()
        mime_type = files.sniff_mime_type(data)
        expected = None
        expected_path = os.path.splitext(path)[0] + ".expected.json"
        if os.path.exists(expected_path):
            with open(expected_path, encoding="utf-8") as expected_file:
                expected = json.load(expected_file)
        samples.append(
            {
                "name": name,
                "data": data,
                "mime_type": mime_type,
                "pages": files.count_pages(data, mime_type) if mime_type else None,
                "size": len(data),
                "expected": expected,
            }
        )
        if max_files and len(samples) >= max_files:
            break
    return samples


def run_one(sample, provider_name, model, api_key, args):
    """Call one provider on one sample. Never raises; returns a result dict."""
    result = {"sample": sample["name"], "provider": provider_name, "model": model}
    started = time.monotonic()
    try:
        adapter = providers.make_provider(
            provider_name,
            api_key,
            model,
            effort=args.effort,
            timeout=args.timeout,
            max_attempts=args.max_attempts,
        )
        extraction = adapter.extract(sample["data"], sample["mime_type"], sample["name"])
    except providers.ProviderError as error:
        result.update(
            ok=False,
            error=str(error),
            attempts=error.attempts,
            duration=time.monotonic() - started,
        )
        return result
    except Exception as exc:  # noqa: BLE001 - one bad call must not stop the comparison
        result.update(
            ok=False,
            error="[unexpected] %s" % providers.sanitize(exc, [api_key]),
            attempts=1,
            duration=time.monotonic() - started,
        )
        return result
    free_tier = provider_name == "gemini" and args.gemini_free_tier
    result.update(
        ok=True,
        data=extraction.data,
        attempts=extraction.attempts,
        duration=extraction.duration,
        input_tokens=extraction.input_tokens,
        output_tokens=extraction.output_tokens,
        cost=pricing.estimate_cost(model, extraction.input_tokens, extraction.output_tokens, free_tier=free_tier),
        schema_errors=schema.validate(extraction.data),
    )
    if not result["schema_errors"]:
        result["checks"] = checks.run_checks(extraction.data, tolerance=args.tolerance, company_cuit=args.company_cuit)
        result["summary"] = checks.summary_fields(extraction.data)
    return result


def save_raw(result, output_dir):
    raw_dir = os.path.join(output_dir, "raw")
    os.makedirs(raw_dir, exist_ok=True)
    base = "%s__%s__%s.json" % (os.path.splitext(result["sample"])[0], result["provider"], result["model"])
    with open(os.path.join(raw_dir, base), "w", encoding="utf-8") as raw_file:
        json.dump(
            {k: v for k, v in result.items() if k not in ("summary",)},
            raw_file,
            ensure_ascii=False,
            indent=2,
            default=str,
        )


def fmt_money(value):
    if value is None:
        return "n/d"
    return "US$ %.4f" % value


def fmt_check(item):
    mark = {True: "OK", False: "FAIL", None: "n/a"}[item["ok"]]
    return "%s %s" % (item["check"], mark)


def md_escape(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def build_report(samples, results, args, combos, dry_run_estimates=None):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    out = []
    out.append("# AI provider comparison: vendor invoices\n")
    out.append(
        "Generated %s. Schema v%s, prompt v%s, prices as of %s (estimates, the provider's invoice is the truth).\n"
        % (now, schema.SCHEMA_VERSION, PROMPT_VERSION, pricing.PRICES_AS_OF)
    )
    out.append("Models: %s. Effort: %s. Totals tolerance: %s.\n" % (", ".join("%s/%s" % c for c in combos), args.effort, args.tolerance))
    if args.gemini_free_tier:
        out.append(
            "> Gemini ran on the **free tier**: cost shown as 0. Google uses free-tier prompts and responses "
            "to improve its products, so real client invoices should go through a paid key.\n"
        )

    out.append("\n## Samples\n")
    out.append("| File | Type | Pages | Size (KB) | Expected values | Notes |")
    out.append("|---|---|---|---|---|---|")
    for sample in samples:
        note = ""
        if sample["mime_type"] in (files.MIME_PNG, files.MIME_JPEG) and sample["size"] > LARGE_IMAGE_BYTES:
            note = "image over 7.5 MB: may exceed Claude's 10 MB (base64) image limit"
        out.append(
            "| %s | %s | %s | %.0f | %s | %s |"
            % (
                md_escape(sample["name"]),
                sample["mime_type"] or "UNSUPPORTED",
                sample["pages"] or "?",
                sample["size"] / 1024,
                "yes" if sample["expected"] else "no",
                note,
            )
        )

    if dry_run_estimates is not None:
        out.append("\n## Dry run estimate (no API calls)\n")
        out.append("| Provider / model | Est. input tokens | Est. output tokens | Est. cost | Cost of %d |" % BATCH_SIZE_FOR_ESTIMATE)
        out.append("|---|---|---|---|---|")
        for (provider_name, model), (tokens_in, tokens_out, cost, n) in dry_run_estimates.items():
            per_invoice = cost / n if cost is not None and n else None
            out.append(
                "| %s / %s | %d | %d | %s | %s |"
                % (
                    provider_name,
                    model,
                    tokens_in,
                    tokens_out,
                    fmt_money(cost),
                    fmt_money(per_invoice * BATCH_SIZE_FOR_ESTIMATE if per_invoice is not None else None),
                )
            )
        return "\n".join(out) + "\n"

    by_sample = {}
    for result in results:
        by_sample.setdefault(result["sample"], []).append(result)

    out.append("\n## Results per invoice\n")
    for sample in samples:
        sample_results = by_sample.get(sample["name"], [])
        out.append("\n### %s\n" % md_escape(sample["name"]))
        if not sample_results:
            out.append("Not sent (unsupported file type).\n")
            continue
        out.append("| Provider / model | Time (s) | Tries | Tokens in | Tokens out | Cost | Result | Failed checks |")
        out.append("|---|---|---|---|---|---|---|---|")
        for result in sample_results:
            label = "%s / %s" % (result["provider"], result["model"])
            if not result["ok"]:
                out.append(
                    "| %s | %.1f | %s | | | | ERROR: %s | |"
                    % (label, result["duration"], result.get("attempts", 1), md_escape(result["error"]))
                )
                continue
            if result["schema_errors"]:
                verdict = "INVALID SCHEMA: %s" % md_escape("; ".join(result["schema_errors"][:3]))
                failed = ""
            else:
                data = result["data"]
                if not data.get("is_invoice"):
                    verdict = "not an invoice: %s" % md_escape(data.get("not_invoice_reason") or "")
                elif not data.get("processable"):
                    verdict = "not processable: %s" % md_escape(data.get("not_processable_reason"))
                else:
                    verdict = "OK"
                failed = ", ".join(
                    md_escape("%s (%s)" % (c["check"], c["detail"])) for c in result["checks"] if c["ok"] is False
                )
            out.append(
                "| %s | %.1f | %s | %s | %s | %s | %s | %s |"
                % (
                    label,
                    result["duration"],
                    result["attempts"],
                    result["input_tokens"],
                    result["output_tokens"],
                    fmt_money(result["cost"]),
                    verdict,
                    failed,
                )
            )

        summaries = [(r["provider"] + "/" + r["model"], r["summary"]) for r in sample_results if r.get("summary")]
        expected = sample["expected"] or {}
        fields = list(summaries[0][1].keys()) if summaries else []
        differing = []
        for field in fields:
            values = [s[field] for _label, s in summaries]
            same = all(checks.values_equal(values[0], v) for v in values[1:])
            matches_expected = field not in expected or all(checks.values_equal(expected[field], v) for v in values)
            if not same or not matches_expected:
                differing.append(field)
        if summaries and differing:
            header = "| Field | " + " | ".join(label for label, _s in summaries) + (" | Expected |" if expected else " |")
            out.append("\nFields that differ%s:\n" % (" or do not match the expected values" if expected else ""))
            out.append(header)
            out.append("|---" * (len(summaries) + 1 + (1 if expected else 0)) + "|")
            for field in differing:
                row = "| %s | " % field + " | ".join(md_escape(s[field]) for _label, s in summaries)
                if expected:
                    row += " | %s" % md_escape(expected.get(field, ""))
                out.append(row + " |")
        elif summaries:
            out.append("\nAll providers agree on every key field%s.\n" % (" and match the expected values" if expected else ""))

    out.append("\n## Conclusion\n")
    out.append(
        "| Provider / model | Success | Schema OK | Avg time (s) | p90 time (s) | Avg cost / invoice | "
        "Invoices/hour (x%d parallel) | Cost of %d | Cost of %d (batch API, -50%%) | Checks failed | Expected fields hit |"
        % (args.concurrency, BATCH_SIZE_FOR_ESTIMATE, BATCH_SIZE_FOR_ESTIMATE)
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for provider_name, model in combos:
        rows = [r for r in results if r["provider"] == provider_name and r["model"] == model]
        if not rows:
            continue
        ok_rows = [r for r in rows if r["ok"]]
        valid_rows = [r for r in ok_rows if not r["schema_errors"]]
        durations = [r["duration"] for r in ok_rows]
        costs = [r["cost"] for r in ok_rows if r["cost"] is not None]
        avg_time = statistics.mean(durations) if durations else None
        p90 = sorted(durations)[max(0, int(round(0.9 * len(durations))) - 1)] if durations else None
        avg_cost = statistics.mean(costs) if costs else None
        per_hour = int(3600 * args.concurrency / avg_time) if avg_time else None
        failed_checks = sum(1 for r in valid_rows for c in r["checks"] if c["ok"] is False)
        hits = total_expected = 0
        for r in valid_rows:
            expected = next((s["expected"] for s in samples if s["name"] == r["sample"]), None) or {}
            for field, value in expected.items():
                if field in r["summary"]:
                    total_expected += 1
                    hits += checks.values_equal(value, r["summary"][field])
        out.append(
            "| %s / %s | %d/%d | %d/%d | %s | %s | %s | %s | %s | %s | %d | %s |"
            % (
                provider_name,
                model,
                len(ok_rows),
                len(rows),
                len(valid_rows),
                len(ok_rows),
                "%.1f" % avg_time if avg_time else "n/d",
                "%.1f" % p90 if p90 else "n/d",
                fmt_money(avg_cost),
                per_hour or "n/d",
                fmt_money(avg_cost * BATCH_SIZE_FOR_ESTIMATE if avg_cost is not None else None),
                fmt_money(avg_cost * BATCH_SIZE_FOR_ESTIMATE * pricing.BATCH_DISCOUNT if avg_cost is not None else None),
                failed_checks,
                "%d/%d" % (hits, total_expected) if total_expected else "n/a",
            )
        )
    out.append(
        "\nInvoices/hour assumes %d calls in parallel and no rate limiting; the real ceiling is also bounded by "
        "each provider's requests and tokens per minute for your account tier. The batch API column is only "
        "a reference: batch jobs can take up to 24 hours.\n" % args.concurrency
    )
    return "\n".join(out) + "\n"


def dry_run(samples, combos, args):
    estimates = {}
    for provider_name, model in combos:
        tokens_in = tokens_out = 0
        cost = 0.0
        count = 0
        for sample in samples:
            if not sample["mime_type"]:
                continue
            pages = sample["pages"] or 1
            sample_in = EST_PROMPT_TOKENS + pages * EST_TOKENS_PER_PAGE.get(provider_name, 4000)
            tokens_in += sample_in
            tokens_out += EST_OUTPUT_TOKENS
            free_tier = provider_name == "gemini" and args.gemini_free_tier
            sample_cost = pricing.estimate_cost(model, sample_in, EST_OUTPUT_TOKENS, free_tier=free_tier)
            cost = None if sample_cost is None or cost is None else cost + sample_cost
            count += 1
        estimates[(provider_name, model)] = (tokens_in, tokens_out, cost, count)
    return estimates


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--samples", default=DEFAULT_SAMPLES, help="folder with PDF / JPG / PNG invoices")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="folder for the report and raw JSON")
    parser.add_argument("--providers", default="anthropic,openai,gemini")
    parser.add_argument(
        "--models",
        default="",
        help="override default models, e.g. anthropic=claude-haiku-5-5,gemini=gemini-3.5-flash-lite",
    )
    parser.add_argument("--extra-models", default="", help="additional models to compare, same format")
    parser.add_argument("--effort", default="low", help="reasoning effort sent to every provider (default: low)")
    parser.add_argument("--company-cuit", help="CUIT of the receiving company, to check the receiver CUIT")
    parser.add_argument("--tolerance", type=float, default=1.0, help="totals tolerance in document currency")
    parser.add_argument("--concurrency", type=int, default=4, help="parallel API calls")
    parser.add_argument("--timeout", type=int, default=providers.DEFAULT_TIMEOUT)
    parser.add_argument("--max-attempts", type=int, default=4)
    parser.add_argument("--max-files", type=int)
    parser.add_argument("--gemini-free-tier", action="store_true", help="Gemini key is free tier: cost 0")
    parser.add_argument("--dry-run", action="store_true", help="no API calls: count pages and estimate cost")
    args = parser.parse_args(argv)

    wanted = [p.strip() for p in args.providers.split(",") if p.strip()]
    unknown = set(wanted) - set(KEY_ENV)
    if unknown:
        raise SystemExit("unknown providers: %s" % ", ".join(sorted(unknown)))
    overrides = parse_models(args.models)
    extras = parse_models(args.extra_models)
    combos = []
    for provider_name in wanted:
        for model in overrides.get(provider_name, [pricing.DEFAULT_MODELS[provider_name]]) + extras.get(provider_name, []):
            combos.append((provider_name, model))

    samples = collect_samples(args.samples, args.max_files)
    if not samples:
        raise SystemExit("no files in %s" % args.samples)
    os.makedirs(args.output, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(args.output, "report_%s.md" % stamp)

    if args.dry_run:
        report = build_report(samples, [], args, combos, dry_run(samples, combos, args))
    else:
        keys = {p: os.environ.get(KEY_ENV[p]) for p in wanted}
        active = [(p, m) for p, m in combos if keys.get(p)]
        for provider_name in sorted({p for p, _m in combos if not keys.get(p)}):
            print("skipping %s: %s is not set" % (provider_name, KEY_ENV[provider_name]), file=sys.stderr)
        if not active:
            raise SystemExit("no API key set; use --dry-run to test without keys")
        jobs = [(s, p, m) for s in samples if s["mime_type"] for p, m in active]
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            futures = {pool.submit(run_one, s, p, m, keys[p], args): (s["name"], p, m) for s, p, m in jobs}
            for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
                result = future.result()
                results.append(result)
                save_raw(result, args.output)
                status = "ok" if result["ok"] else "error"
                print("[%d/%d] %s %s/%s: %s" % (done, len(jobs), result["sample"], result["provider"], result["model"], status))
        order = {c: i for i, c in enumerate(active)}
        results.sort(key=lambda r: (r["sample"], order[(r["provider"], r["model"])]))
        report = build_report(samples, results, args, active)

    with open(report_path, "w", encoding="utf-8") as report_file:
        report_file.write(report)
    print("report: %s" % report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
