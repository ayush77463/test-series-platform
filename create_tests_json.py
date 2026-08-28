from pathlib import Path
from bs4 import BeautifulSoup
import json
import re


# ============================================================
# CONFIGURATION
# ============================================================

QUESTIONS_ROOT = Path("questions")
OUTPUT_ROOT = Path("data")

# Default test settings
DEFAULT_DURATION_MINUTES = 180

# Change these later according to your actual test pattern
DEFAULT_MARKS = {
    "mcq": 1,
    "msq": 1,
    "nat": 1,
}

DEFAULT_NEGATIVE_MARKS = {
    "mcq": 0,
    "msq": 0,
    "nat": 0,
}


# ============================================================
# UTILITY FUNCTIONS
# ============================================================

def clean_text(text):
    """Clean excessive whitespace while preserving normal text."""

    if not text:
        return ""

    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def extract_question_number(soup, filename):
    """
    Extract question number.

    First tries:
        Question No. 47

    If not found, falls back to:
        question_047.html
    """

    qnum_element = soup.select_one("#playerQNum")

    if qnum_element:
        match = re.search(
            r"Question\s*No\.?\s*(\d+)",
            qnum_element.get_text(" ", strip=True),
            re.IGNORECASE
        )

        if match:
            return int(match.group(1))

    match = re.search(r"question[_-]?(\d+)", filename, re.IGNORECASE)

    if match:
        return int(match.group(1))

    return None


def extract_question_html(soup):
    """
    Extract the actual question body.

    Keeps HTML so MathJax/SVG/images can be rendered later.
    """

    question_container = soup.select_one("#playerQText")

    if not question_container:
        return ""

    return question_container.decode_contents()


def extract_question_text(soup):
    """
    Extract plain-text version of the question.

    Useful for searching/filtering later.
    """

    question_container = soup.select_one("#playerQText")

    if not question_container:
        return ""

    return clean_text(question_container.get_text(" ", strip=True))


def extract_question_images(soup):
    """
    Extract images appearing inside the question body.
    """

    question_container = soup.select_one("#playerQText")

    if not question_container:
        return []

    images = []

    for img in question_container.find_all("img"):

        src = img.get("src")

        if src:
            images.append({
                "src": src,
                "alt": img.get("alt", "")
            })

    return images


def extract_solution_image(soup):
    """
    Extract solution image from the solution section.
    """

    solution = soup.select_one("#psbDetails")

    if not solution:
        return None

    img = solution.find("img")

    if not img:
        return None

    return {
        "src": img.get("src"),
        "alt": img.get("alt", "solution")
    }


# ============================================================
# OPTION EXTRACTION
# ============================================================

def extract_options(soup):
    """
    Extract MCQ/MSQ options.

    Works with:
        <label class="player-opt">
            <input ...>
            <span>Option text</span>
        </label>
    """

    options_container = soup.select_one("#playerOptions")

    if not options_container:
        return []

    options = []

    labels = options_container.select("label.player-opt")

    for index, label in enumerate(labels):

        input_element = label.find("input")

        # Ignore inputs that aren't actual options
        if not input_element:
            continue

        # Remove input from copied HTML
        input_copy = input_element.extract()

        # Remove solution tag from option HTML
        solution_tag = label.select_one(".solution-tag")

        if solution_tag:
            solution_tag.extract()

        option_html = label.decode_contents()

        option_text = clean_text(
            label.get_text(" ", strip=True)
        )

        # Was this option marked correct by scraper?
        is_correct = "correct-bg" in label.get("class", [])

        options.append({
            "index": index,
            "label": chr(ord("A") + index),
            "text": option_text,
            "html": option_html,
            "correct": is_correct
        })

    return options


# ============================================================
# CORRECT ANSWER EXTRACTION
# ============================================================

def extract_correct_options(options):
    """
    Get indexes of correct MCQ/MSQ options.
    """

    correct = []

    for option in options:

        if option["correct"]:
            correct.append(option["index"])

    return correct


def extract_correct_answer_label(soup):
    """
    Extract:

        Correct Answer: D

    or:

        Correct Answer: 150 to 150
    """

    element = soup.select_one("#psbCorrectLabel")

    if not element:
        return None

    text = clean_text(element.get_text(" ", strip=True))

    match = re.search(
        r"Correct\s*Answer\s*:\s*(.*)",
        text,
        re.IGNORECASE
    )

    if match:
        return clean_text(match.group(1))

    return None


# ============================================================
# NAT / RANGE EXTRACTION
# ============================================================

def extract_nat_range(soup):
    """
    Extract NAT answer range.

    Example:

        Correct Answer Range: 150 to 150

    Returns:

        {
            "min": 150.0,
            "max": 150.0
        }
    """

    options_container = soup.select_one("#playerOptions")

    if not options_container:
        return None

    text = clean_text(
        options_container.get_text(" ", strip=True)
    )

    match = re.search(
        r"Correct\s*Answer\s*Range\s*:\s*"
        r"([-+]?\d*\.?\d+)"
        r"\s*(?:to|-)\s*"
        r"([-+]?\d*\.?\d+)",
        text,
        re.IGNORECASE
    )

    if not match:
        return None

    minimum = float(match.group(1))
    maximum = float(match.group(2))

    # Convert 150.0 -> 150
    if minimum.is_integer():
        minimum = int(minimum)

    if maximum.is_integer():
        maximum = int(maximum)

    return {
        "min": minimum,
        "max": maximum
    }


# ============================================================
# QUESTION TYPE DETECTION
# ============================================================

def detect_question_type(soup, options, nat_range):
    """
    Detect:

        MCQ
        MSQ
        NAT

    Logic:

        NAT:
            Has Correct Answer Range

        MCQ/MSQ:
            Has options

        MCQ:
            Exactly one correct option

        MSQ:
            More than one correct option
    """

    if nat_range is not None:
        return "nat"

    if not options:
        return "unknown"

    correct_count = len(
        extract_correct_options(options)
    )

    if correct_count > 1:
        return "msq"

    return "mcq"


# ============================================================
# OPTION CLEANUP
# ============================================================

def remove_internal_fields(options):
    """
    Remove parser-only 'correct' field from final option data.

    We store correct answer separately.
    """

    cleaned = []

    for option in options:

        cleaned.append({
            "label": option["label"],
            "text": option["text"],
            "html": option["html"]
        })

    return cleaned


# ============================================================
# PARSE ONE QUESTION
# ============================================================

def parse_question(html_file):
    """
    Parse a single HTML question file.
    """

    html = html_file.read_text(
        encoding="utf-8",
        errors="ignore"
    )

    soup = BeautifulSoup(html, "lxml")

    # --------------------------------------------------------
    # Basic information
    # --------------------------------------------------------

    question_number = extract_question_number(
        soup,
        html_file.name
    )

    question_html = extract_question_html(soup)

    question_text = extract_question_text(soup)

    question_images = extract_question_images(soup)

    solution_image = extract_solution_image(soup)

    # --------------------------------------------------------
    # Options
    # --------------------------------------------------------

    options = extract_options(soup)

    correct_options = extract_correct_options(options)

    # --------------------------------------------------------
    # NAT
    # --------------------------------------------------------

    nat_range = extract_nat_range(soup)

    # --------------------------------------------------------
    # Detect type
    # --------------------------------------------------------

    question_type = detect_question_type(
        soup,
        options,
        nat_range
    )

    # --------------------------------------------------------
    # Build answer information
    # --------------------------------------------------------

    answer = {}

    if question_type == "mcq":

        if correct_options:
            answer["correct_option"] = correct_options[0]

            answer["correct_label"] = chr(
                ord("A") + correct_options[0]
            )

        else:
            answer["correct_option"] = None
            answer["correct_label"] = None

    elif question_type == "msq":

        answer["correct_options"] = correct_options

        answer["correct_labels"] = [
            chr(ord("A") + index)
            for index in correct_options
        ]

    elif question_type == "nat":

        answer["min"] = nat_range["min"]
        answer["max"] = nat_range["max"]

    # --------------------------------------------------------
    # Final question object
    # --------------------------------------------------------

    question = {

        "id": question_number,

        "type": question_type,

        "question": question_text,

        "question_html": question_html,

        "question_images": question_images,

        "options": remove_internal_fields(options),

        "answer": answer,

        "solution_image": solution_image,

        "marks": DEFAULT_MARKS.get(
            question_type,
            1
        ),

        "negative_marks": DEFAULT_NEGATIVE_MARKS.get(
            question_type,
            0
        )
    }

    return question


# ============================================================
# PARSE ONE TEST
# ============================================================

def parse_test(test_folder):
    """
    Parse all question HTML files inside one test folder.
    """

    print()
    print("=" * 60)
    print(f"Parsing: {test_folder.name}")
    print("=" * 60)

    html_files = sorted(
        test_folder.glob("question_*.html")
    )

    if not html_files:
        print("❌ No question HTML files found.")
        return None

    questions = []

    errors = []

    for html_file in html_files:

        try:

            question = parse_question(html_file)

            if question["id"] is None:
                raise ValueError(
                    "Could not determine question number"
                )

            questions.append(question)

            print(
                f"✓ Q{question['id']:03d} "
                f"[{question['type'].upper()}]"
            )

        except Exception as e:

            errors.append({
                "file": html_file.name,
                "error": str(e)
            })

            print(
                f"❌ {html_file.name}: {e}"
            )

    # Sort by question number
    questions.sort(
        key=lambda q: q["id"]
    )

    # --------------------------------------------------------
    # Test metadata
    # --------------------------------------------------------

    test_id = re.sub(
        r"[^a-zA-Z0-9]+",
        "_",
        test_folder.name
    ).strip("_").lower()

    test = {

        "test_id": test_id,

        "title": test_folder.name,

        "duration_minutes": DEFAULT_DURATION_MINUTES,

        "total_questions": len(questions),

        "questions": questions,

        "parser_info": {
            "source_folder": test_folder.name,
            "errors": errors
        }
    }

    return test


# ============================================================
# VALIDATION
# ============================================================

def validate_test(test):
    """
    Print a detailed validation report.
    """

    questions = test["questions"]

    print()
    print("=" * 60)
    print("VALIDATION REPORT")
    print("=" * 60)

    type_counts = {
        "mcq": 0,
        "msq": 0,
        "nat": 0,
        "unknown": 0
    }

    missing_answers = []
    missing_images = []

    question_numbers = []

    for q in questions:

        qtype = q["type"]

        if qtype not in type_counts:
            type_counts["unknown"] += 1
        else:
            type_counts[qtype] += 1

        question_numbers.append(q["id"])

        # ----------------------------------------------------
        # Answer validation
        # ----------------------------------------------------

        answer = q["answer"]

        if qtype == "mcq":

            if answer.get("correct_option") is None:
                missing_answers.append(q["id"])

        elif qtype == "msq":

            if not answer.get("correct_options"):
                missing_answers.append(q["id"])

        elif qtype == "nat":

            if (
                answer.get("min") is None
                or answer.get("max") is None
            ):
                missing_answers.append(q["id"])

        # ----------------------------------------------------
        # Question image validation
        # ----------------------------------------------------

        if not q["question_images"]:

            # Not necessarily an error.
            # Some questions may be text-only.
            pass

    # --------------------------------------------------------
    # Duplicate questions
    # --------------------------------------------------------

    duplicates = []

    seen = set()

    for number in question_numbers:

        if number in seen:
            duplicates.append(number)

        seen.add(number)

    # --------------------------------------------------------
    # Print report
    # --------------------------------------------------------

    print(
        f"Total questions : {len(questions)}"
    )

    print(
        f"MCQ             : {type_counts['mcq']}"
    )

    print(
        f"MSQ             : {type_counts['msq']}"
    )

    print(
        f"NAT             : {type_counts['nat']}"
    )

    print(
        f"Unknown         : {type_counts['unknown']}"
    )

    print()

    print(
        f"Missing answers : {len(missing_answers)}"
    )

    if missing_answers:

        print(
            "Questions:",
            missing_answers
        )

    print(
        f"Duplicate IDs   : {len(duplicates)}"
    )

    if duplicates:

        print(
            "Questions:",
            duplicates
        )

    print(
        f"Parser errors   : {len(test['parser_info']['errors'])}"
    )

    if test["parser_info"]["errors"]:

        for error in test["parser_info"]["errors"]:

            print(
                f"  {error['file']}: "
                f"{error['error']}"
            )

    print()

    if (
        not missing_answers
        and not duplicates
        and not test["parser_info"]["errors"]
        and type_counts["unknown"] == 0
    ):

        print("🎉 VALIDATION PASSED!")

    else:

        print("⚠️ VALIDATION NEEDS ATTENTION!")


# ============================================================
# MAIN
# ============================================================

def main():

    OUTPUT_ROOT.mkdir(
        parents=True,
        exist_ok=True
    )

    if not QUESTIONS_ROOT.exists():

        print(
            f"❌ Folder not found: "
            f"{QUESTIONS_ROOT}"
        )

        return

    test_folders = [
        folder
        for folder in QUESTIONS_ROOT.iterdir()
        if folder.is_dir()
    ]

    if not test_folders:

        print(
            "❌ No test folders found."
        )

        return

    print()
    print("🚀 QUESTION PARSER")
    print("=" * 60)

    for test_folder in test_folders:

        test = parse_test(test_folder)

        if test is None:
            continue

        validate_test(test)

        # ----------------------------------------------------
        # Output filename
        # ----------------------------------------------------

        output_file = OUTPUT_ROOT / (
            f"{test['test_id']}.json"
        )

        with output_file.open(
            "w",
            encoding="utf-8"
        ) as f:

            json.dump(
                test,
                f,
                indent=2,
                ensure_ascii=False
            )

        print()
        print(
            f"💾 Saved: {output_file}"
        )

    print()
    print("=" * 60)
    print("✅ DONE")
    print("=" * 60)


if __name__ == "__main__":
    main()