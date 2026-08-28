from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from pathlib import Path
from urllib.parse import urljoin, urlparse
import base64
import hashlib
import json
import mimetypes
import re


# ============================================================
# SETTINGS
# ============================================================

TEST_URL = "https://test.mohitwithglasses.art/"
LOGIN_STATE = "login_state.json"
OUTPUT_FOLDER = Path("questions")

HEADLESS = False
MANUAL_NAVIGATION = True


# ============================================================
# HELPERS
# ============================================================

def safe_filename(text):
    text = re.sub(r'[<>:"/\\|?*]', "_", text or "")
    return text.strip(" .") or "untitled"


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def unique_name(url, content_type=""):
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()

    if not suffix:
        suffix = mimetypes.guess_extension(
            content_type.split(";")[0].strip()
        ) or ".bin"

    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    return f"{digest}{suffix}"


# ============================================================
# TEST LIST
# ============================================================

def wait_for_test_list(page):
    page.locator("#testListGrid").wait_for(
        state="visible",
        timeout=20_000,
    )


def get_test_cards(page):
    return page.locator("#testListGrid .test-card")


def get_test_name(card):
    # Both Start Test and View Result buttons carry data-name.
    buttons = card.locator("button.btn-start-test")

    for i in range(buttons.count()):
        name = buttons.nth(i).get_attribute("data-name")
        if name:
            return name.strip()

    try:
        lines = [
            x.strip()
            for x in card.inner_text().splitlines()
            if x.strip()
        ]
        return lines[0] if lines else None
    except Exception:
        return None


def get_view_result_button(card):
    """
    Attempted test example:

        <button class="btn-start-test attempted"
                data-name="..."
                onclick="openPastResult(this.dataset.name)">
            View Result
        </button>

    We identify it by the actual button text rather than assuming
    every attempted card has the same surrounding markup.
    """

    buttons = card.locator("button.btn-start-test")

    for i in range(buttons.count()):
        button = buttons.nth(i)

        try:
            text = re.sub(
                r"\s+",
                " ",
                button.inner_text().strip(),
            ).lower()

            if "view result" in text:
                return button

            # Extra-safe fallback: the site's attempted button
            # uses openPastResult(...) in onclick.
            onclick = (
                button.get_attribute("onclick") or ""
            ).lower()

            if "openpastresult" in onclick:
                return button

        except Exception:
            continue

    return None


def find_next_test(page, processed_tests):
    """
    IMPORTANT:
    We intentionally search for ATTEMPTED tests.

    The old scraper searched for an unattempted Start Test button.
    Since the tests have already been attempted, that returned
    nothing and the main loop immediately closed the browser.
    """

    cards = get_test_cards(page)

    for i in range(cards.count()):
        card = cards.nth(i)
        name = get_test_name(card)

        if not name or name in processed_tests:
            continue

        view_result = get_view_result_button(card)

        if view_result is not None:
            return name, view_result

    return None, None


# ============================================================
# OPEN EXISTING RESULT
# ============================================================

def open_past_result(page, view_result_button):
    """
    Open an already-attempted test.

    IMPORTANT:
    Playwright's normal click() can fail on this site because the
    test-card button can be considered non-actionable even though
    the site's own JS can click it. The DOM itself contains:

        onclick="openPastResult(this.dataset.name)"

    Therefore we trigger the element's native DOM click. This
    invokes the exact same onclick handler without Playwright's
    visibility/stability check.
    """

    name = view_result_button.get_attribute("data-name")

    if not name:
        raise RuntimeError(
            "View Result button has no data-name."
        )

    before_url = page.url

    # Native DOM click: bypasses Playwright actionability problems.
    view_result_button.evaluate(
        "(el) => el.click()"
    )

    # The site may navigate normally OR update the current page
    # through JavaScript. Wait for the actual result-page control.
    solutions = page.locator(
        "button.ra-btn"
    ).filter(
        has_text=re.compile(r"View\s*Solutions", re.I)
    )

    try:
        solutions.wait_for(
            state="visible",
            timeout=30_000,
        )
        return
    except PlaywrightTimeoutError:
        pass

    # Give a normal navigation a little more time if applicable.
    try:
        page.wait_for_url(
            lambda url: url != before_url,
            timeout=10_000,
        )
    except PlaywrightTimeoutError:
        pass

    try:
        solutions.wait_for(
            state="visible",
            timeout=15_000,
        )
        return
    except PlaywrightTimeoutError:
        raise RuntimeError(
            f"Opened View Result for '{name}', but "
            f"'View Solutions' was not found. "
            f"Current URL: {page.url}"
        )


def open_view_solutions(page):
    """
    Open the solution player.

    Use native DOM click here too. It avoids another possible
    actionability failure on this site's result-page controls.
    """

    button = page.locator(
        "button.ra-btn"
    ).filter(
        has_text=re.compile(r"View\s*Solutions", re.I)
    )

    button.wait_for(
        state="visible",
        timeout=30_000,
    )

    button.first.evaluate(
        "(el) => el.click()"
    )

    page.locator(".player-qbody").wait_for(
        state="visible",
        timeout=30_000,
    )

    # Section bar is not mandatory for a one-section test.
    # The question body is the actual success condition.


# ============================================================
# SECTION HANDLING
# ============================================================

def get_section_tabs(page):
    # Prefer the exact container visible in the supplied DOM.
    tabs = page.locator(
        "#playerSectionTabsContainer .player-sectiontab"
    )

    if tabs.count():
        return tabs

    return page.locator(
        ".player-sectiontab"
    )


def get_section_name(tab, index):
    text = re.sub(
        r"\s+",
        " ",
        tab.inner_text().strip(),
    )

    # Remove the small info icon's accidental text if necessary.
    text = re.sub(
        r"\s+i\s*$",
        "",
        text,
        flags=re.I,
    )

    return text or f"Section {index + 1}"


def switch_to_section(page, index):
    tabs = get_section_tabs(page)

    if not tabs.count():
        page.locator(".player-qbody").wait_for(
            state="visible",
            timeout=15_000,
        )
        return

    if index >= tabs.count():
        raise RuntimeError(
            f"Section index {index} is no longer available."
        )

    tab = tabs.nth(index)

    classes = tab.get_attribute("class") or ""

    if "active" not in classes.split():
        tab.evaluate("(el) => el.click()")

    # Do not rely only on DOM timing. Wait until the selected tab
    # is actually active.
    try:
        page.wait_for_function(
            """index => {
                const tabs = document.querySelectorAll(
                    '#playerSectionTabsContainer .player-sectiontab'
                );

                if (!tabs.length) {
                    return true;
                }

                return !!tabs[index] &&
                       tabs[index].classList.contains('active');
            }""",
            arg=index,
            timeout=10_000,
        )
    except PlaywrightTimeoutError:
        # The question content may already have changed even if
        # the site's active class is updated unusually.
        pass

    page.locator(".player-qbody").wait_for(
        state="visible",
        timeout=15_000,
    )


# ============================================================
# QUESTION NAVIGATION
# ============================================================

def get_question_buttons(page):
    containers = [
        "#playerQGrid button",
        ".player-qgrid button",
    ]

    buttons = None

    for selector in containers:
        candidate = page.locator(selector)
        if candidate.count():
            buttons = candidate
            break

    if buttons is None:
        return []

    numeric = []

    for i in range(buttons.count()):
        button = buttons.nth(i)

        try:
            text = re.sub(
                r"\s+",
                "",
                button.inner_text(),
            )

            if re.fullmatch(r"\d+", text):
                numeric.append(button)

        except Exception:
            continue

    return numeric


def detect_total_questions(page):
    return len(get_question_buttons(page))


def current_question_signature(qbody):
    try:
        return qbody.evaluate(
            """el => ({
                html: el.innerHTML,
                text: el.innerText
            })"""
        )
    except Exception:
        return {
            "html": "",
            "text": "",
        }


def wait_for_question_change(page, old_signature):
    try:
        page.wait_for_function(
            """oldHtml => {
                const el = document.querySelector('.player-qbody');
                return el && el.innerHTML !== oldHtml;
            }""",
            arg=old_signature["html"],
            timeout=10_000,
        )
    except PlaywrightTimeoutError:
        # Some sites mutate the question via child nodes in a way
        # that can make a direct HTML comparison unreliable.
        pass


def open_question(page, qbody, button):
    classes = button.get_attribute("class") or ""
    aria_current = button.get_attribute("aria-current")

    if (
        "active" in classes.split()
        or aria_current == "true"
    ):
        return

    old = current_question_signature(qbody)

    button.scroll_into_view_if_needed()
    button.evaluate("(el) => el.click()")

    wait_for_question_change(
        page,
        old,
    )


# ============================================================
# CSS / RENDERING DEPENDENCIES
# ============================================================

def capture_style_dependencies(context, page, test_folder):
    styles_dir = test_folder / "styles"
    styles_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    inline_styles = page.locator(
        "style"
    ).evaluate_all(
        "els => els.map(x => x.textContent || '')"
    )

    stylesheet_urls = page.locator(
        'link[rel="stylesheet"]'
    ).evaluate_all(
        "links => links.map(x => x.href).filter(Boolean)"
    )

    downloaded = []

    for index, url in enumerate(
        stylesheet_urls,
        start=1,
    ):
        try:
            response = context.request.get(
                url,
                timeout=30_000,
            )

            if not response.ok:
                continue

            css = response.text()

            filename = f"source_{index:03}.css"

            (styles_dir / filename).write_text(
                css,
                encoding="utf-8",
            )

            downloaded.append(
                f'@import url("styles/{filename}");'
            )

        except Exception:
            continue

    if inline_styles:
        (styles_dir / "inline.css").write_text(
            "\n\n".join(inline_styles),
            encoding="utf-8",
        )

        downloaded.append(
            '@import url("styles/inline.css");'
        )

    (test_folder / "styles.css").write_text(
        "\n".join(downloaded),
        encoding="utf-8",
    )

    return {
        "external_stylesheets": stylesheet_urls,
        "downloaded_stylesheets": downloaded,
        "inline_style_blocks": len(inline_styles),
    }


def make_standalone_html(
    body_html,
    title,
):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="../styles.css">
</head>
<body>
{body_html}
</body>
</html>
"""


# ============================================================
# ASSETS
# ============================================================

def data_url_to_bytes(data_url):
    header, data = data_url.split(",", 1)

    content_type = (
        header.split(";")[0]
        .split(":")[-1]
    )

    if ";base64" in header:
        return (
            base64.b64decode(data),
            content_type,
        )

    return (
        data.encode("utf-8"),
        content_type,
    )


def download_asset(
    context,
    page,
    url,
    asset_dir,
):
    if not url:
        return None

    if url.startswith("data:"):
        try:
            content, content_type = data_url_to_bytes(url)

            filename = unique_name(
                url,
                content_type,
            )

            (asset_dir / filename).write_bytes(
                content
            )

            return filename

        except Exception:
            return None

    if url.startswith("blob:"):
        try:
            result = page.evaluate(
                """async url => {
                    const response = await fetch(url);
                    const blob = await response.blob();
                    const buffer = await blob.arrayBuffer();

                    const bytes = new Uint8Array(buffer);
                    let binary = "";
                    const chunk = 0x8000;

                    for (let i = 0; i < bytes.length; i += chunk) {
                        binary += String.fromCharCode(
                            ...bytes.subarray(i, i + chunk)
                        );
                    }

                    return {
                        type: blob.type,
                        data: btoa(binary)
                    };
                }""",
                url,
            )

            content = base64.b64decode(
                result["data"]
            )

            filename = unique_name(
                url,
                result["type"],
            )

            (asset_dir / filename).write_bytes(
                content
            )

            return filename

        except Exception:
            return None

    absolute_url = urljoin(
        page.url,
        url,
    )

    try:
        response = context.request.get(
            absolute_url,
            timeout=30_000,
        )

        if not response.ok:
            return None

        content_type = response.headers.get(
            "content-type",
            "",
        )

        filename = unique_name(
            absolute_url,
            content_type,
        )

        (asset_dir / filename).write_bytes(
            response.body()
        )

        return filename

    except Exception:
        return None


def extract_and_localize_assets(
    context,
    page,
    html,
    asset_dir,
):
    asset_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    replacements = {}

    images = page.locator(
        ".player-qbody img"
    ).evaluate_all(
        """imgs => imgs.map(img => ({
            src: img.currentSrc ||
                 img.getAttribute('src') ||
                 '',
            rawSrc: img.getAttribute('src') || '',
            srcset: img.getAttribute('srcset') || ''
        }))"""
    )

    for item in images:
        candidates = []

        if item["src"]:
            candidates.append(item["src"])

        if item["rawSrc"]:
            candidates.append(item["rawSrc"])

        candidates.extend(
            candidate.strip().split(" ")[0]
            for candidate in item["srcset"].split(",")
            if candidate.strip()
        )

        for url in dict.fromkeys(candidates):
            local = download_asset(
                context,
                page,
                url,
                asset_dir,
            )

            if local:
                replacements[url] = local

    style_urls = page.locator(
        ".player-qbody [style]"
    ).evaluate_all(
        """els => els.flatMap(el => {
            const style = el.getAttribute('style') || '';

            return [...style.matchAll(
                /url\\((['"]?)(.*?)\\1\\)/g
            )]
            .map(m => m[2])
            .filter(Boolean);
        })"""
    )

    for url in dict.fromkeys(style_urls):
        local = download_asset(
            context,
            page,
            url,
            asset_dir,
        )

        if local:
            replacements[url] = local

    for original, local in replacements.items():
        html = html.replace(
            original,
            f"assets/{local}",
        )

    return html, replacements


# ============================================================
# QUESTION METADATA
# ============================================================

def get_question_metadata(
    qbody,
    section_name,
    number,
):
    data = qbody.evaluate(
        """el => {
            const images = [...el.querySelectorAll('img')]
                .map(img => ({
                    src: img.currentSrc || img.src || '',
                    alt: img.alt || '',
                    width: img.getAttribute('width'),
                    height: img.getAttribute('height')
                }));

            const math = [...el.querySelectorAll(
                'math, .math, .katex, .MathJax, mjx-container'
            )].map(x => ({
                tag: x.tagName.toLowerCase(),
                className:
                    x.className?.baseVal ||
                    x.className ||
                    ''
            }));

            const interactive = [...el.querySelectorAll(
                'input, textarea, select, button'
            )].map(x => ({
                tag: x.tagName.toLowerCase(),
                type: x.getAttribute('type'),
                name: x.getAttribute('name'),
                value: x.getAttribute('value'),
                ariaLabel: x.getAttribute('aria-label'),
                placeholder: x.getAttribute('placeholder')
            }));

            return {
                text: el.innerText || '',
                images,
                math,
                interactive
            };
        }"""
    )

    question_type = None

    match = re.search(
        r"Question\s*Type\s*:\s*([A-Za-z0-9_-]+)",
        data["text"],
        re.I,
    )

    if match:
        question_type = match.group(1)

    return {
        "number": number,
        "section": section_name,
        "question_type": question_type,
        "text": data["text"],
        "html_file": f"question_{number:03}.html",
        "images": data["images"],
        "math": data["math"],
        "interactive_elements": data["interactive"],
    }


# ============================================================
# CAPTURE ONE SECTION
# ============================================================

def capture_section(
    context,
    page,
    section_folder,
    section_name,
):
    section_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    qbody = page.locator(".player-qbody")

    qbody.wait_for(
        state="visible",
        timeout=15_000,
    )

    buttons = get_question_buttons(page)
    total = len(buttons)

    if total == 0:
        raise RuntimeError(
            f"No question buttons found in section "
            f"'{section_name}'."
        )

    questions = []

    for number in range(1, total + 1):
        # Re-query because the site's player can rebuild the
        # question grid after section/question changes.
        buttons = get_question_buttons(page)

        if len(buttons) != total:
            total = len(buttons)

        if number > len(buttons):
            raise RuntimeError(
                f"Question {number} disappeared from "
                f"section '{section_name}'."
            )

        open_question(
            page,
            qbody,
            buttons[number - 1],
        )

        metadata = get_question_metadata(
            qbody,
            section_name,
            number,
        )

        html = qbody.evaluate(
            "el => el.outerHTML"
        )

        html, assets = extract_and_localize_assets(
            context,
            page,
            html,
            section_folder / "assets",
        )

        html = make_standalone_html(
            html,
            f"{section_name} - Question {number}",
        )

        html_path = (
            section_folder
            / f"question_{number:03}.html"
        )

        html_path.write_text(
            html,
            encoding="utf-8",
        )

        metadata["assets"] = assets

        questions.append(metadata)

    return {
        "name": section_name,
        "question_count": total,
        "questions": questions,
    }


# ============================================================
# CAPTURE COMPLETE TEST
# ============================================================

def capture_full_test(
    context,
    page,
    test_folder,
    test_name,
):
    test_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    tabs = get_section_tabs(page)
    has_sections = tabs.count() > 0

    section_count = (
        tabs.count()
        if has_sections
        else 1
    )

    rendering = capture_style_dependencies(
        context,
        page,
        test_folder,
    )

    manifest = {
        "test_name": test_name,
        "source_url": page.url,
        "rendering": rendering,
        "sections": [],
    }

    for section_index in range(section_count):
        # Re-query tabs every time because the player can rerender
        # the section bar.
        tabs = get_section_tabs(page)

        if has_sections:
            if section_index >= tabs.count():
                raise RuntimeError(
                    "Section tabs changed while scraping."
                )

            section_name = get_section_name(
                tabs.nth(section_index),
                section_index,
            )

            switch_to_section(
                page,
                section_index,
            )

        else:
            section_name = "Main"

        section_folder = (
            test_folder
            / (
                f"{section_index + 1:02}_"
                f"{safe_filename(section_name)}"
            )
        )

        section_data = capture_section(
            context,
            page,
            section_folder,
            section_name,
        )

        manifest["sections"].append(
            section_data
        )

    write_json(
        test_folder / "test.json",
        manifest,
    )

    return manifest


# ============================================================
# RETURN TO ALL TESTS
# ============================================================

def return_to_test_series(page):
    """
    Current route:

        ALL TESTS
          -> View Result
          -> Result
          -> View Solutions

    Go back until the actual test-list DOM is visible.
    """

    for _ in range(4):
        try:
            if page.locator(
                "#testListGrid"
            ).is_visible():
                return True
        except Exception:
            pass

        try:
            page.go_back(
                wait_until="domcontentloaded",
                timeout=30_000,
            )
        except Exception:
            pass

        try:
            page.locator(
                "#testListGrid"
            ).wait_for(
                state="visible",
                timeout=8_000,
            )

            return True

        except Exception:
            continue

    return False


# ============================================================
# MAIN
# ============================================================

def main():
    OUTPUT_FOLDER.mkdir(
        parents=True,
        exist_ok=True,
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=HEADLESS
        )

        context = browser.new_context(
            storage_state=LOGIN_STATE
        )

        page = context.new_page()

        page.goto(
            TEST_URL,
            wait_until="domcontentloaded",
            timeout=30_000,
        )

        if MANUAL_NAVIGATION:
            input(
                "Navigate to the ALL TESTS page, "
                "then press ENTER..."
            )

        wait_for_test_list(page)

        processed_tests = set()

        while True:
            test_name, view_result = find_next_test(
                page,
                processed_tests,
            )

            if not test_name:
                # No eligible tests remain on this page.
                break

            test_folder = (
                OUTPUT_FOLDER
                / safe_filename(test_name)
            )

            processed_tests.add(test_name)

            try:
                print(f"Scraping: {test_name}")

                # Already attempted:
                # ALL TESTS -> View Result
                open_past_result(
                    page,
                    view_result,
                )

                # Result -> View Solutions
                open_view_solutions(page)

                # Solution player -> every section -> every question
                manifest = capture_full_test(
                    context,
                    page,
                    test_folder,
                    test_name,
                )

                total_questions = sum(
                    section["question_count"]
                    for section in manifest["sections"]
                )

                print(
                    f"  Saved {len(manifest['sections'])} "
                    f"section(s), {total_questions} question(s)."
                )

            except Exception as exc:
                test_folder.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                (test_folder / "ERROR.txt").write_text(
                    f"{type(exc).__name__}: {exc}",
                    encoding="utf-8",
                )

                print(
                    f"  ERROR: {type(exc).__name__}: {exc}"
                )
                print(
                    f"  Test was not saved: {test_folder}"
                )

            finally:
                if not return_to_test_series(page):
                    print(
                        "Could not return to ALL TESTS. "
                        "Stopping safely."
                    )
                    break

        # Keep the browser open so failures can be inspected.
        input("\nFinished. Press ENTER to close the browser...")

        browser.close()


if __name__ == "__main__":
    main()
