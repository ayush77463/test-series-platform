from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth


# ============================================================
# SETTINGS
# ============================================================

QUESTIONS_FOLDER = Path("questions")
PDF_FOLDER = Path("PDF")

PAGE_WIDTH, PAGE_HEIGHT = A4

MARGIN_LEFT = 40
MARGIN_RIGHT = 40
MARGIN_TOP = 45
MARGIN_BOTTOM = 40

MAX_IMAGE_WIDTH = (
    PAGE_WIDTH
    - MARGIN_LEFT
    - MARGIN_RIGHT
)

MAX_IMAGE_HEIGHT = (
    PAGE_HEIGHT
    - MARGIN_TOP
    - MARGIN_BOTTOM
    - 35
)


# ============================================================
# CREATE PDF FOLDER
# ============================================================

PDF_FOLDER.mkdir(
    parents=True,
    exist_ok=True
)


# ============================================================
# NATURAL SORTING
# ============================================================

def question_number(path):

    name = path.stem

    try:
        return int(
            name.split("_")[-1]
        )

    except ValueError:
        return 999999


# ============================================================
# CLEAN PDF FILE NAME
# ============================================================

def safe_filename(name):

    invalid_chars = '<>:"/\\|?*'

    for char in invalid_chars:
        name = name.replace(char, "_")

    return name.strip()


# ============================================================
# DRAW TITLE
# ============================================================

def draw_title(pdf, test_name, question_number):

    pdf.setFont(
        "Helvetica-Bold",
        12
    )

    pdf.drawString(
        MARGIN_LEFT,
        PAGE_HEIGHT - 25,
        f"Question {question_number}"
    )

    pdf.setFont(
        "Helvetica",
        8
    )

    # Keep long test names from overflowing
    available_width = (
        PAGE_WIDTH
        - MARGIN_LEFT
        - MARGIN_RIGHT
        - 100
    )

    text = test_name

    if stringWidth(
        text,
        "Helvetica",
        8
    ) > available_width:

        while (
            len(text) > 10
            and stringWidth(
                text + "...",
                "Helvetica",
                8
            ) > available_width
        ):
            text = text[:-1]

        text += "..."

    pdf.drawRightString(
        PAGE_WIDTH - MARGIN_RIGHT,
        PAGE_HEIGHT - 25,
        text
    )


# ============================================================
# CREATE ONE TEST PDF
# ============================================================

def create_test_pdf(test_folder):

    test_name = test_folder.name

    images = list(
        test_folder.glob("question_*.png")
    )

    images.sort(
        key=question_number
    )

    if not images:

        print(
            f"\nSKIPPING: {test_name}"
        )

        print(
            "Reason: No PNG files found."
        )

        return None


    output_name = (
        safe_filename(test_name)
        + ".pdf"
    )

    output_path = (
        PDF_FOLDER
        / output_name
    )


    print()
    print("=" * 70)
    print(
        f"CREATING PDF: {test_name}"
    )
    print("=" * 70)

    print(
        f"Questions found: {len(images)}"
    )


    pdf = canvas.Canvas(
        str(output_path),
        pagesize=A4
    )


    for index, image_path in enumerate(images, start=1):

        # ----------------------------------------------------
        # Question title
        # ----------------------------------------------------

        draw_title(
            pdf,
            test_name,
            index
        )


        # ----------------------------------------------------
        # Load image
        # ----------------------------------------------------

        image = ImageReader(
            str(image_path)
        )

        image_width, image_height = (
            image.getSize()
        )


        # ----------------------------------------------------
        # Calculate scale
        # ----------------------------------------------------

        scale_x = (
            MAX_IMAGE_WIDTH
            / image_width
        )

        scale_y = (
            MAX_IMAGE_HEIGHT
            / image_height
        )

        scale = min(
            scale_x,
            scale_y
        )


        final_width = (
            image_width
            * scale
        )

        final_height = (
            image_height
            * scale
        )


        # ----------------------------------------------------
        # Center image horizontally
        # ----------------------------------------------------

        x = (
            PAGE_WIDTH
            - final_width
        ) / 2


        # ----------------------------------------------------
        # Place image below title
        # ----------------------------------------------------

        y = (
            PAGE_HEIGHT
            - MARGIN_TOP
            - final_height
        )


        # ----------------------------------------------------
        # Draw image
        # ----------------------------------------------------

        pdf.drawImage(
            image,
            x,
            y,
            width=final_width,
            height=final_height,
            preserveAspectRatio=True,
            mask="auto"
        )


        # ----------------------------------------------------
        # New PDF page
        # ----------------------------------------------------

        pdf.showPage()


        print(
            f"  Added Question {index}: "
            f"{image_path.name}"
        )


    # --------------------------------------------------------
    # Save PDF
    # --------------------------------------------------------

    pdf.save()


    print()
    print(
        f"SUCCESS: {output_path}"
    )

    return output_path


# ============================================================
# MAIN
# ============================================================

def main():

    print()
    print("=" * 70)
    print("QUESTION IMAGE → PDF CONVERTER")
    print("=" * 70)


    if not QUESTIONS_FOLDER.exists():

        print()
        print(
            f"ERROR: Folder not found:"
            f" {QUESTIONS_FOLDER}"
        )

        return


    # --------------------------------------------------------
    # Find test folders
    # --------------------------------------------------------

    test_folders = [
        folder
        for folder in QUESTIONS_FOLDER.iterdir()
        if folder.is_dir()
    ]


    test_folders.sort(
        key=lambda x: x.name.lower()
    )


    print()
    print(
        f"Test folders found: "
        f"{len(test_folders)}"
    )


    if not test_folders:

        print()
        print(
            "ERROR: No test folders found."
        )

        return


    # --------------------------------------------------------
    # Create PDFs
    # --------------------------------------------------------

    created_pdfs = []


    for test_folder in test_folders:

        pdf_path = create_test_pdf(
            test_folder
        )

        if pdf_path:

            created_pdfs.append(
                pdf_path
            )


    # --------------------------------------------------------
    # Final summary
    # --------------------------------------------------------

    print()
    print("=" * 70)
    print("PDF CREATION FINISHED")
    print("=" * 70)

    print()
    print(
        f"Tests converted: "
        f"{len(created_pdfs)}"
    )

    print()
    print(
        "PDFs saved in:"
    )

    print(
        PDF_FOLDER.resolve()
    )

    print()


# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":

    main()