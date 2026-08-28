from playwright.sync_api import sync_playwright
import os
import re
import time


# ============================================================
# SETTINGS
# ============================================================

TEST_URL = "https://test.mohitwithglasses.art/"

OUTPUT_FOLDER = "questions"

os.makedirs(OUTPUT_FOLDER, exist_ok=True)


# ============================================================
# HELPER: SAFE FILE / FOLDER NAME
# ============================================================

def safe_filename(text):

    text = re.sub(
        r'[<>:"/\\|?*]',
        '_',
        text
    )

    return text.strip()


# ============================================================
# WAIT FOR TEST LIST
# ============================================================

def wait_for_test_list(page):

    print()
    print("=" * 60)
    print("WAITING FOR TEST LIST")
    print("=" * 60)

    page.locator(
        "#testListGrid"
    ).wait_for(
        state="visible",
        timeout=20000
    )

    page.wait_for_timeout(1000)

    print("Test list is visible.")


# ============================================================
# GET ALL TEST CARDS
# ============================================================

def get_test_cards(page):

    cards = page.locator(
        "#testListGrid .test-card"
    )

    return cards


# ============================================================
# GET TEST NAME
# ============================================================

def get_test_name(card):

    start_button = card.locator(
        "button.btn-start-test"
    )

    if start_button.count() > 0:

        name = start_button.first.get_attribute(
            "data-name"
        )

        if name:
            return name.strip()

    # Fallback
    try:

        text = card.inner_text()

        lines = [
            line.strip()
            for line in text.split("\n")
            if line.strip()
        ]

        if lines:
            return lines[0]

    except:
        pass

    return None


# ============================================================
# CHECK WHETHER TEST IS ACTUALLY UNATTEMPTED
# ============================================================

def is_unattempted_test(card):

    # Strongest check:
    # an unattempted test has the Start Test button.

    start_button = card.locator(
        "button.btn-start-test"
    )

    if start_button.count() == 0:
        return False

    try:

        if not start_button.first.is_visible():
            return False

    except:
        return False

    # Also check card text.
    try:

        text = card.inner_text().lower()

        if "reattempt" in text:
            return False

        if "view result" in text:
            return False

    except:
        pass

    return True


# ============================================================
# PRINT TEST LIST
# ============================================================

def print_test_list(page):

    cards = get_test_cards(page)

    total = cards.count()

    print()
    print("=" * 60)
    print("TEST LIST")
    print("=" * 60)

    for index in range(total):

        card = cards.nth(index)

        name = get_test_name(card)

        if not name:
            name = f"UNKNOWN TEST {index + 1}"

        if is_unattempted_test(card):
            status = "UNATTEMPTED"
        else:
            status = "COMPLETED / NOT AVAILABLE"

        print()
        print(
            f"{index + 1}. {name}"
        )

        print(
            f"   Status: {status}"
        )

    print()
    print(
        f"TOTAL TEST CARDS: {total}"
    )


# ============================================================
# FIND NEXT TEST
# ============================================================

def find_next_test(page, processed_tests):

    cards = get_test_cards(page)

    total = cards.count()

    for index in range(total):

        card = cards.nth(index)

        name = get_test_name(card)

        if not name:
            continue

        # ----------------------------------------------------
        # NEVER process the same test twice in this run
        # ----------------------------------------------------

        if name in processed_tests:

            print()
            print(
                f"Skipping already processed test:"
            )

            print(
                f"  {name}"
            )

            continue

        # ----------------------------------------------------
        # Only select genuinely unattempted tests
        # ----------------------------------------------------

        if not is_unattempted_test(card):

            print()
            print(
                f"Skipping completed/unavailable test:"
            )

            print(
                f"  {name}"
            )

            continue

        # ----------------------------------------------------
        # Found next test
        # ----------------------------------------------------

        start_button = card.locator(
            "button.btn-start-test"
        ).first

        return name, start_button

    return None, None


# ============================================================
# START TEST
# ============================================================

def start_test(page, start_button, test_name):

    print()
    print("=" * 60)
    print("STARTING TEST")
    print("=" * 60)

    print()
    print(
        f"Test: {test_name}"
    )

    try:

        start_button.scroll_into_view_if_needed()

        start_button.click(
            timeout=15000
        )

        print(
            "Start Test clicked."
        )

    except Exception as e:

        print()
        print(
            "ERROR clicking Start Test:"
        )

        print(e)

        return False

    # --------------------------------------------------------
    # Instructions
    # --------------------------------------------------------

    print()
    print(
        "Waiting for instructions..."
    )

    consent_checkbox = page.locator(
        "#examConsentBox"
    )

    try:

        consent_checkbox.wait_for(
            state="visible",
            timeout=20000
        )

    except Exception as e:

        print(
            "ERROR: Instructions did not appear."
        )

        print(e)

        return False

    print(
        "Instructions opened."
    )

    # --------------------------------------------------------
    # Check consent
    # --------------------------------------------------------

    try:

        if not consent_checkbox.is_checked():

            consent_checkbox.check()

        print(
            "Consent checkbox checked."
        )

    except Exception as e:

        print(
            "ERROR checking consent:"
        )

        print(e)

        return False

    # --------------------------------------------------------
    # Begin button
    # --------------------------------------------------------

    begin_button = page.locator(
        "#examBeginBtn"
    )

    try:

        begin_button.wait_for(
            state="visible",
            timeout=15000
        )

    except Exception as e:

        print(
            "ERROR: Begin button not found."
        )

        print(e)

        return False

    print()
    print(
        "Waiting for 'I am ready to begin'..."
    )

    enabled = False

    for _ in range(150):

        try:

            if not begin_button.is_disabled():

                enabled = True

                break

        except:
            pass

        page.wait_for_timeout(100)

    if not enabled:

        print()
        print(
            "ERROR: Begin button remained disabled."
        )

        return False

    try:

        begin_button.click(
            timeout=15000
        )

    except Exception as e:

        print(
            "ERROR clicking Begin:"
        )

        print(e)

        return False

    print(
        "Test started."
    )

    # --------------------------------------------------------
    # Wait for question page
    # --------------------------------------------------------

    qbody = page.locator(
        ".player-qbody"
    )

    try:

        qbody.wait_for(
            state="visible",
            timeout=20000
        )

    except Exception as e:

        print(
            "ERROR: Question page did not load."
        )

        print(e)

        return False

    print(
        "Question page loaded."
    )

    return True


# ============================================================
# SUBMIT TEST
# ============================================================

def submit_test(page):

    print()
    print("=" * 60)
    print("SUBMITTING TEST")
    print("=" * 60)

    submit_button = page.locator(
        ".pf-submit-btn"
    )

    try:

        submit_button.wait_for(
            state="visible",
            timeout=20000
        )

        submit_button.scroll_into_view_if_needed()

        submit_button.click(
            timeout=15000
        )

        print(
            "Submit clicked."
        )

    except Exception as e:

        print(
            "ERROR clicking Submit:"
        )

        print(e)

        return False

    # --------------------------------------------------------
    # Confirmation modal
    # --------------------------------------------------------

    print()
    print(
        "Waiting for confirmation..."
    )

    yes_button = page.locator(
        "button.summary-yes"
    )

    try:

        yes_button.wait_for(
            state="visible",
            timeout=20000
        )

    except Exception as e:

        print(
            "ERROR: Submission confirmation "
            "did not appear."
        )

        print(e)

        return False

    try:

        yes_button.click(
            timeout=15000
        )

    except Exception as e:

        print(
            "ERROR clicking Yes:"
        )

        print(e)

        return False

    print(
        "Submission confirmed."
    )

    return True


# ============================================================
# OPEN VIEW SOLUTIONS
# ============================================================

def open_view_solutions(page):

    print()
    print("=" * 60)
    print("WAITING FOR RESULT PAGE")
    print("=" * 60)

    view_solutions = page.locator(
        "button.ra-btn"
    ).filter(
        has_text="View Solutions"
    )

    try:

        view_solutions.wait_for(
            state="visible",
            timeout=40000
        )

    except Exception as e:

        print(
            "ERROR: View Solutions did not appear."
        )

        print(e)

        return False

    print(
        "Result page loaded."
    )

    try:

        view_solutions.click(
            timeout=15000
        )

    except Exception as e:

        print(
            "ERROR clicking View Solutions:"
        )

        print(e)

        return False

    print(
        "View Solutions clicked."
    )

    # --------------------------------------------------------
    # Wait for solution page
    # --------------------------------------------------------

    qbody = page.locator(
        ".player-qbody"
    )

    try:

        qbody.wait_for(
            state="visible",
            timeout=20000
        )

    except Exception as e:

        print(
            "ERROR: Solution page did not load."
        )

        print(e)

        return False

    page.wait_for_timeout(1000)

    print(
        "Solutions opened."
    )

    return True


# ============================================================
# DETECT TOTAL QUESTIONS
# ============================================================

def detect_total_questions(page):

    print()
    print("=" * 60)
    print("DETECTING TOTAL QUESTIONS")
    print("=" * 60)

    # --------------------------------------------------------
    # Primary selector
    # --------------------------------------------------------

    question_buttons = page.locator(
        "#playerQGrid button"
    )

    try:

        count = question_buttons.count()

    except:

        count = 0

    print()
    print(
        f"Primary question buttons: {count}"
    )

    if count > 0:
        return count

    # --------------------------------------------------------
    # Alternate selector
    # --------------------------------------------------------

    question_buttons = page.locator(
        ".player-qgrid button"
    )

    try:

        count = question_buttons.count()

    except:

        count = 0

    print(
        f"Alternate question buttons: {count}"
    )

    if count > 0:
        return count

    # --------------------------------------------------------
    # Last-resort extraction
    # --------------------------------------------------------

    try:

        body_text = page.locator(
            "body"
        ).inner_text()

        numbers = re.findall(
            r"\b(\d+)\b",
            body_text
        )

        numeric_values = []

        for value in numbers:

            try:

                number = int(value)

                if 1 <= number <= 500:

                    numeric_values.append(
                        number
                    )

            except:
                pass

        if numeric_values:

            detected = max(
                numeric_values
            )

            print(
                f"Fallback detected: {detected}"
            )

            return detected

    except:
        pass

    return 0


# ============================================================
# CAPTURE ONE QUESTION
# ============================================================

def capture_question(
    page,
    qbody,
    test_folder,
    question_number
):

    print()
    print(
        "=" * 60
    )

    print(
        f"CAPTURING QUESTION "
        f"{question_number}"
    )

    print(
        "=" * 60
    )

    # --------------------------------------------------------
    # Remove previous clone
    # --------------------------------------------------------

    page.evaluate("""
        () => {

            const old =
                document.getElementById(
                    "scraper-question-copy"
                );

            if (old) {
                old.remove();
            }
        }
    """)

    # --------------------------------------------------------
    # Create isolated clone
    # --------------------------------------------------------

    qbody.evaluate("""
        element => {

            const clone =
                element.cloneNode(true);

            clone.id =
                "scraper-question-copy";

            document.body.appendChild(clone);

            clone.style.position =
                "absolute";

            clone.style.left =
                "0";

            clone.style.top =
                "0";

            clone.style.width =
                element.clientWidth + "px";

            clone.style.height =
                "auto";

            clone.style.maxHeight =
                "none";

            clone.style.overflow =
                "visible";

            clone.style.zIndex =
                "999999";

            clone.style.background =
                "white";

            clone.style.pointerEvents =
                "none";

            const children =
                clone.querySelectorAll("*");

            children.forEach(child => {

                child.style.maxHeight =
                    "none";

                if (
                    child.scrollHeight >
                    child.clientHeight
                ) {

                    child.style.height =
                        "auto";

                    child.style.overflow =
                        "visible";
                }
            });
        }
    """)

    # --------------------------------------------------------
    # Allow images / equations to render
    # --------------------------------------------------------

    page.wait_for_timeout(1000)

    clone = page.locator(
        "#scraper-question-copy"
    )

    # --------------------------------------------------------
    # Screenshot
    # --------------------------------------------------------

    filename = os.path.join(
        test_folder,
        f"question_{question_number:03}.png"
    )

    clone.screenshot(
        path=filename
    )

    print(
        f"SUCCESS: {filename}"
    )

    # --------------------------------------------------------
    # Save HTML
    # --------------------------------------------------------

    html_filename = os.path.join(
        test_folder,
        f"question_{question_number:03}.html"
    )

    html_content = clone.evaluate(
        "element => element.outerHTML"
    )

    with open(
        html_filename,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(
            html_content
        )

    print(
        f"HTML saved: {html_filename}"
    )

    # --------------------------------------------------------
    # Remove clone
    # --------------------------------------------------------

    clone.evaluate(
        "element => element.remove()"
    )

    print(
        "Temporary clone removed."
    )


# ============================================================
# CAPTURE ALL SOLUTIONS
# ============================================================

def capture_all_questions(
    page,
    test_folder
):

    qbody = page.locator(
        ".player-qbody"
    )

    total_questions = detect_total_questions(
        page
    )

    print()
    print(
        f"TOTAL QUESTIONS FOUND: "
        f"{total_questions}"
    )

    if total_questions <= 0:

        print()
        print(
            "ERROR: Could not determine "
            "question count."
        )

        return False

    # --------------------------------------------------------
    # Capture questions
    # --------------------------------------------------------

    for question_number in range(
        1,
        total_questions + 1
    ):

        # ----------------------------------------------------
        # Capture current question
        # ----------------------------------------------------

        capture_question(
            page,
            qbody,
            test_folder,
            question_number
        )

        # ----------------------------------------------------
        # Finished
        # ----------------------------------------------------

        if question_number == total_questions:

            print()
            print(
                "=" * 60
            )

            print(
                "ALL QUESTIONS CAPTURED!"
            )

            print(
                "=" * 60
            )

            break

        # ----------------------------------------------------
        # Save old question text
        # ----------------------------------------------------

        try:

            old_text = qbody.inner_text()

        except:

            old_text = ""

        # ----------------------------------------------------
        # Find Next button
        # ----------------------------------------------------

        next_button = page.get_by_role(
            "button",
            name="Next",
            exact=True
        )

        if next_button.count() == 0:

            print()
            print(
                "=" * 60
            )

            print(
                "ERROR: Next button not found."
            )

            print(
                "=" * 60
            )

            return False

        # ----------------------------------------------------
        # Click Next
        # ----------------------------------------------------

        next_number = (
            question_number + 1
        )

        print()
        print(
            f"Moving to Question "
            f"{next_number}..."
        )

        try:

            next_button.click(
                timeout=15000
            )

        except Exception as e:

            print(
                "ERROR clicking Next:"
            )

            print(e)

            return False

        # ----------------------------------------------------
        # Wait for question change
        # ----------------------------------------------------

        loaded = False

        for _ in range(200):

            try:

                current_text = (
                    qbody.inner_text()
                )

            except:

                current_text = ""

            content_changed = (
                current_text != old_text
            )

            expected_question = (
                f"Question No. {next_number}"
            )

            question_visible = (
                expected_question
                in current_text
            )

            if (
                content_changed
                and question_visible
            ):

                loaded = True

                break

            page.wait_for_timeout(100)

        if loaded:

            print()
            print(
                f"Question {next_number} "
                f"loaded successfully."
            )

        else:

            print()
            print(
                "=" * 60
            )

            print(
                f"ERROR: Question "
                f"{next_number} "
                f"did not load."
            )

            print(
                "=" * 60
            )

            print()
            print(
                "Current question text:"
            )

            try:
                print(
                    qbody.inner_text()
                )
            except:
                pass

            return False

    return True


# ============================================================
# RETURN TO TEST SERIES
# ============================================================

def return_to_test_series(page):

    print()
    print("=" * 60)
    print("RETURNING TO TEST SERIES")
    print("=" * 60)

    # --------------------------------------------------------
    # Browser BACK
    #
    # According to your site flow:
    #
    # Solution page
    #       ↓ Back
    # All Tests page
    # --------------------------------------------------------

    try:

        page.go_back(
            wait_until="domcontentloaded",
            timeout=30000
        )

        print(
            "Browser back executed."
        )

    except Exception as e:

        print()
        print(
            "WARNING: Browser back had an issue:"
        )

        print(e)

        # We still continue and check
        # whether the test list is present.

    # --------------------------------------------------------
    # Wait for test list
    # --------------------------------------------------------

    try:

        page.locator(
            "#testListGrid"
        ).wait_for(
            state="visible",
            timeout=30000
        )

    except Exception as e:

        print()
        print(
            "ERROR: Test series page "
            "did not return."
        )

        print(e)

        return False

    page.wait_for_timeout(1500)

    print(
        "All Tests page loaded."
    )

    return True


# ============================================================
# PROCESS ONE TEST
# ============================================================

def process_one_test(
    page,
    test_name,
    start_button
):

    # --------------------------------------------------------
    # Create folder
    # --------------------------------------------------------

    folder_name = safe_filename(
        test_name
    )

    test_folder = os.path.join(
        OUTPUT_FOLDER,
        folder_name
    )

    os.makedirs(
        test_folder,
        exist_ok=True
    )

    print()
    print(
        "OUTPUT FOLDER:"
    )

    print(
        os.path.abspath(
            test_folder
        )
    )

    # --------------------------------------------------------
    # Start
    # --------------------------------------------------------

    if not start_test(
        page,
        start_button,
        test_name
    ):

        return False

    # --------------------------------------------------------
    # Submit
    # --------------------------------------------------------

    if not submit_test(page):

        return False

    # --------------------------------------------------------
    # View Solutions
    # --------------------------------------------------------

    if not open_view_solutions(page):

        return False

    # --------------------------------------------------------
    # Capture
    # --------------------------------------------------------

    success = capture_all_questions(
        page,
        test_folder
    )

    if success:

        print()
        print("=" * 60)

        print(
            f"TEST COMPLETED: "
            f"{test_name}"
        )

        print(
            "=" * 60
        )

    else:

        print()
        print("=" * 60)

        print(
            f"TEST HAD CAPTURE ERRORS: "
            f"{test_name}"
        )

        print("=" * 60)

    return success


# ============================================================
# MAIN PROGRAM
# ============================================================

with sync_playwright() as p:

    print()
    print("=" * 60)
    print("STARTING PLAYWRIGHT")
    print("=" * 60)

    browser = p.chromium.launch(
        headless=False
    )

    context = browser.new_context(
        storage_state="login_state.json"
    )

    page = context.new_page()

    # ========================================================
    # OPEN WEBSITE
    # ========================================================

    print()
    print(
        "Opening website..."
    )

    page.goto(
        TEST_URL,
        wait_until="domcontentloaded",
        timeout=30000
    )

    # ========================================================
    # MANUAL NAVIGATION
    # ========================================================

    print()
    print("=" * 60)
    print("MANUAL STEP")
    print("=" * 60)

    print()
    print(
        "In the browser:"
    )

    print(
        "1. Click Learn"
    )

    print(
        "2. Open DEMO Practice Test Series"
    )

    print(
        "3. Open the page showing ALL TESTS"
    )

    print()
    print(
        "When all test cards are visible,"
    )

    print(
        "come back here and press ENTER."
    )

    input(
        "\nPress ENTER to start automation..."
    )

    # ========================================================
    # WAIT FOR TEST LIST
    # ========================================================

    wait_for_test_list(
        page
    )

    # ========================================================
    # DISCOVER TESTS
    # ========================================================

    print_test_list(
        page
    )

    # ========================================================
    # PROCESSED TEST SET
    #
    # THIS IS THE IMPORTANT FIX.
    #
    # Once a test is completed, its name is
    # permanently stored here during this run.
    #
    # Therefore it can NEVER be selected again.
    # ========================================================

    processed_tests = set()

    # ========================================================
    # MAIN TEST-SERIES LOOP
    # ========================================================

    while True:

        print()
        print("=" * 60)
        print("SEARCHING FOR NEXT TEST")
        print("=" * 60)

        # ----------------------------------------------------
        # Find next genuinely unattempted test
        # ----------------------------------------------------

        test_name, start_button = find_next_test(
            page,
            processed_tests
        )

        # ----------------------------------------------------
        # No more tests
        # ----------------------------------------------------

        if test_name is None:

            print()
            print("=" * 60)

            print(
                "NO MORE UNATTEMPTED TESTS"
            )

            print("=" * 60)

            break

        # ----------------------------------------------------
        # IMPORTANT:
        #
        # Mark the test BEFORE starting it.
        #
        # Even if something weird happens later,
        # this test will not be selected again.
        # ----------------------------------------------------

        processed_tests.add(
            test_name
        )

        print()
        print("=" * 60)
        print("NEXT TEST SELECTED")
        print("=" * 60)

        print()
        print(
            test_name
        )

        # ----------------------------------------------------
        # Process complete test
        # ----------------------------------------------------

        success = process_one_test(
            page,
            test_name,
            start_button
        )

        # ----------------------------------------------------
        # Return to test list
        # ----------------------------------------------------

        if not return_to_test_series(
            page
        ):

            print()
            print(
                "ERROR: Could not return "
                "to test list."
            )

            break

        # ----------------------------------------------------
        # Show updated list
        # ----------------------------------------------------

        print_test_list(
            page
        )

        # ----------------------------------------------------
        # Small pause before next test
        # ----------------------------------------------------

        page.wait_for_timeout(
            1000
        )

    # ========================================================
    # FINAL REPORT
    # ========================================================

    print()
    print("=" * 60)
    print("AUTOMATION FINISHED")
    print("=" * 60)

    print()
    print(
        f"Tests processed: "
        f"{len(processed_tests)}"
    )

    print()
    print(
        "Processed tests:"
    )

    for index, name in enumerate(
        processed_tests,
        start=1
    ):

        print(
            f"{index}. {name}"
        )

    print()
    print(
        "Screenshots and HTML saved in:"
    )

    print(
        os.path.abspath(
            OUTPUT_FOLDER
        )
    )

    print()
    print(
        "Browser will remain open."
    )

    input(
        "\nPress ENTER to close the browser..."
    )

    browser.close()