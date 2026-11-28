import json
import re
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright


def fill_html_form(form_url, profile_path):
    """Fill a page by URL or attach to the currently focused Chromium tab."""
    sensitive_labels = ("password", "passcode", "one-time code", "otp", "captcha")
    attestation_labels = ("terms", "agree", "consent", "certify", "confirm", "accept")
    def norm(value):
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    def lookup(mapping, descriptor):
        target = norm(descriptor)
        for key, value in mapping.items():
            key_norm = norm(key)
            if key_norm and (key_norm == target or key_norm in target):
                return key, value
        return None, None

    current_tab = form_url.strip().upper() == "CURRENT_TAB"
    parsed = None if current_tab else urlparse(form_url)
    if parsed is not None and parsed.scheme not in {"http", "https", "file"}:
        raise ValueError("Enter CURRENT_TAB, an http(s) URL, or a file:// URL for the form.")

    profile_file = Path(profile_path).expanduser().resolve(strict=True)
    profile = json.loads(profile_file.read_text(encoding="utf-8"))
    fields = profile.get("fields", {})
    files = profile.get("files", {})
    if not isinstance(fields, dict) or not isinstance(files, dict):
        raise ValueError("Profile JSON must contain object-valued 'fields' and 'files' sections.")

    plan = []
    review = []
    with sync_playwright() as playwright:
        if current_tab:
            endpoint = "http://127.0.0.1:9222"
            try:
                browser = playwright.chromium.connect_over_cdp(endpoint)
            except Exception as exc:
                raise RuntimeError(
                    "Could not attach to Chrome. Start Chrome with --remote-debugging-port=9222 "
                    "and a separate --user-data-dir, open the form in that window, then retry. "
                    f"CDP endpoint: {endpoint}; detail: {exc}"
                )
            if not browser.contexts or not browser.contexts[0].pages:
                browser.close()
                raise RuntimeError("The debugging Chrome has no open tab. Open the form and retry.")
            context = browser.contexts[0]
            pages = context.pages
            focused_pages = [candidate for candidate in pages if candidate.evaluate("() => document.hasFocus()")]
            visible_pages = [candidate for candidate in pages if candidate.evaluate("() => document.visibilityState === 'visible'")]
            page = (focused_pages or visible_pages or pages)[-1]
            page_url = page.url
            parsed = urlparse(page_url)
            if parsed.scheme not in {"http", "https", "file"}:
                browser.close()
                raise ValueError(f"The focused browser tab is not a web page: {page_url}")
            print(f"Attached to current browser tab: {page_url}")
        else:
            browser = playwright.chromium.launch(headless=False)
            page = browser.new_page()
            page.goto(form_url, wait_until="load")
            page.wait_for_timeout(500)
            page_url = form_url

        local_page = parsed.scheme == "file" or parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        host = parsed.hostname or "local HTML file"
        controls = page.locator("input, textarea, select").all()

        for control in controls:
            meta = control.evaluate("""el => ({
                tag: el.tagName.toLowerCase(),
                type: (el.type || '').toLowerCase(),
                name: el.name || '',
                id: el.id || '',
                placeholder: el.placeholder || '',
                aria: el.getAttribute('aria-label') || '',
                labels: Array.from(el.labels || []).map(label => label.innerText.trim()),
                value: el.value || '',
                required: Boolean(el.required)
            })""")
            field_label = " ".join([meta["name"], meta["id"], meta["placeholder"], meta["aria"]] + meta["labels"])
            input_type = "select" if meta["tag"] == "select" else meta["type"]
            if input_type in {"hidden", "submit", "button", "reset", "image"}:
                continue

            lowered = field_label.lower()
            if any(term in lowered for term in sensitive_labels):
                review.append(field_label.strip() or input_type + " field")
                continue
            if any(term in lowered for term in attestation_labels) and input_type in {"checkbox", "radio"}:
                review.append(field_label.strip() or "confirmation field")
                continue

            if input_type == "file":
                profile_key, file_value = lookup(files, field_label)
                if not file_value:
                    if meta["required"]:
                        review.append(field_label.strip() or "required file upload")
                    continue
                file_values = file_value if isinstance(file_value, list) else [file_value]
                resolved = []
                for selected in file_values:
                    candidate = Path(selected).expanduser()
                    if not candidate.is_absolute():
                        candidate = profile_file.parent / candidate
                    if not candidate.is_file():
                        raise FileNotFoundError(f"Profile upload does not exist: {candidate}")
                    resolved.append(str(candidate.resolve()))
                plan.append({"kind": "file", "control": control, "paths": resolved, "label": field_label.strip() or input_type, "profile_key": profile_key})
                continue

            profile_key, value = lookup(fields, field_label)
            if value is None or value == "":
                if meta["required"]:
                    review.append(field_label.strip() or "required field")
                continue
            if input_type == "password":
                review.append(field_label.strip() or "password field")
                continue
            plan.append({"kind": input_type or meta["tag"], "control": control, "value": value, "meta": meta, "label": field_label.strip() or input_type, "profile_key": profile_key})

        if not local_page and plan:
            print(f"External form host: {host}")
            print("Profile fields to enter: " + "; ".join(f"{item['label']} (profile: {item['profile_key']})" for item in plan if item["kind"] != "file"))
            print("Files to attach: " + "; ".join(Path(path).name for item in plan if item["kind"] == "file" for path in item["paths"]))
            approval = input("This page may receive these values. Type YES to fill it, or anything else to cancel: ").strip()
            if approval != "YES":
                browser.close()
                return {"cancelled": True, "submitted": False, "host": host}

        filled = 0
        uploaded = 0
        for item in plan:
            control = item["control"]
            kind = item["kind"]
            value = item.get("value")
            if kind == "file":
                paths = item["paths"]
                control.set_input_files(paths if len(paths) > 1 else paths[0])
                uploaded += len(paths)
            elif kind == "checkbox":
                if isinstance(value, list):
                    selected = any(norm(option) == norm(item["meta"]["value"]) or norm(option) in norm(item["label"]) for option in value)
                else:
                    selected = bool(value)
                if selected:
                    control.check()
                else:
                    control.uncheck()
                filled += 1
            elif kind == "radio":
                option_text = " ".join(item["meta"]["labels"] + [item["meta"]["value"]])
                if norm(value) == norm(item["meta"]["value"]) or norm(value) in norm(option_text):
                    control.check()
                    filled += 1
            elif kind == "select":
                try:
                    control.select_option(value=str(value))
                except Exception:
                    control.select_option(label=str(value))
                filled += 1
            elif kind == "range" and isinstance(value, (str, int, float)):
                control.evaluate("(el, nextValue) => { el.value = nextValue; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }", str(value))
                filled += 1
            elif isinstance(value, (str, int, float)):
                control.fill(str(value))
                filled += 1

        print(f"Filled {filled} field(s) and selected {uploaded} upload(s). The agent did not submit the form.")
        if review:
            print("Review these unmatched required, password, or confirmation fields: " + "; ".join(review))
        if current_tab:
            input("Review the open tab. Submit manually if appropriate, then press Enter to disconnect (the browser stays open). ")
        else:
            input("Review the open browser. Submit manually if appropriate, then press Enter here to close it. ")
        browser.close()

    return {"filled_fields": filled, "selected_uploads": uploaded, "unmatched_or_manual": review, "submitted": False, "host": host}
