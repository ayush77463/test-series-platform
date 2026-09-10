/*
 * GATE Practice Test Platform — Exam Engine (Phase 2)
 * ====================================================
 *
 * Handles:
 * - Question navigation and rendering (MCQ/MSQ/NAT)
 * - Question state tracking (Not Visited / Not Answered / Answered / Marked / Answered+Marked)
 * - Countdown timer (synced with server start time)
 * - Answer persistence
 * - Submit flow with confirmation
 * - Bookmark and Mark for Review
 * - Question palette
 * - Auto-save answers periodically
 */

// ──────────────────────────────────────────────────────────
// GLOBALS
// ──────────────────────────────────────────────────────────

// State management
let currentIndex = 0;
let answers = {};       // { index: value } — MCQ: int, MSQ: [int], NAT: string
let questionStates = {}; // { index: 'not_visited' | 'not_answered' | 'answered' | 'marked' | 'answered_marked' }
let bookmarks = {};     // { index: true/false }
let timerInterval = null;
let remainingSeconds = 0;
let autoSaveInterval = null;

function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
}

// ──────────────────────────────────────────────────────────
// INITIALIZATION
// ──────────────────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', function () {
    // Only run exam engine on exam page
    if (typeof EXAM_DATA === 'undefined') {
        // Home page — setup search
        initSearch();
        return;
    }

    initExam();
});


function initExam() {
    const questions = EXAM_DATA.questions;
    remainingSeconds = EXAM_DATA.remainingSeconds;
    
    // Load initial bookmarks
    if (EXAM_DATA.bookmarks) {
        bookmarks = Object.assign({}, EXAM_DATA.bookmarks);
    }

    // Initialize all questions as not_visited
    for (let i = 0; i < questions.length; i++) {
        questionStates[i] = 'not_visited';
    }

    // Build palette
    buildPalette();

    // Initialize palette mobile state
    if (window.innerWidth <= 768) {
        document.getElementById('examPalette').classList.remove('mobile-open');
    }

    // Load first question
    loadQuestion(0);

    // Start timer and autosave only if not in practice mode
    if (!EXAM_DATA.isPracticeMode) {
        startTimer();
        autoSaveInterval = setInterval(autoSave, 30000);
        setInterval(syncTimer, 60000);
    }
}


// ──────────────────────────────────────────────────────────
// QUESTION RENDERING
// ──────────────────────────────────────────────────────────

function loadQuestion(index) {
    const questions = EXAM_DATA.questions;
    if (index < 0 || index >= questions.length) return;

    currentIndex = index;
    const q = questions[index];

    // Mark as visited (if first time)
    if (questionStates[index] === 'not_visited') {
        questionStates[index] = 'not_answered';
    }

    // Update header labels
    updateHeaderLabels(q);

    // Update question content
    const contentEl = document.getElementById('questionContent');
    contentEl.innerHTML = q.question_html || `<p>${escapeHtml(q.question)}</p>`;

    // Type and marks badges
    document.getElementById('qTypeBadge').textContent = q.type.toUpperCase();
    document.getElementById('qTypeBadge').className = 'q-type-badge badge-' + q.type;
    document.getElementById('qMarksBadge').textContent = q.marks + ' Mark' + (q.marks > 1 ? 's' : '');

    // Negative marks display
    if (q.type === 'mcq' && q.negative_marks > 0) {
        document.getElementById('qMarksBadge').textContent += ' (−' + formatFraction(q.negative_marks) + ')';
    }

    // Health badge
    const healthBadge = document.getElementById('qHealthBadge');
    if (q.render_status === 'warning' || q.render_status === 'broken') {
        healthBadge.style.display = 'inline-block';
        healthBadge.textContent = '⚠ Rendering issue';
        healthBadge.className = 'q-health-badge status-' + q.render_status;
    } else {
        healthBadge.style.display = 'none';
    }

    // Render answer area
    renderAnswerArea(q, index);

    // Update bookmark button
    updateBookmarkButton(index);

    // Update mark for review button
    updateMarkReviewButton(index);

    // Update navigation buttons
    document.getElementById('btnPrev').disabled = (index === 0);

    // Save & Next text
    const btnSaveNext = document.getElementById('btnSaveNext');
    if (EXAM_DATA.isPracticeMode) {
        if (index === questions.length - 1) {
            btnSaveNext.textContent = 'Finish';
            btnSaveNext.style.display = 'none';
        } else {
            btnSaveNext.innerHTML = 'Next ❯';
            btnSaveNext.style.display = 'inline-block';
        }
    } else {
        if (index === questions.length - 1) {
            btnSaveNext.textContent = 'Save';
        } else {
            btnSaveNext.innerHTML = 'Save & Next →';
        }
    }

    // Update palette
    updatePalette();

    // Trigger MathJax re-render
    if (window.MathJax && MathJax.typesetPromise) {
        MathJax.typesetPromise([contentEl]).catch(function(err) {});
    }
}


function updateHeaderLabels(q) {
    const sectionLabel = document.getElementById('sectionLabel');
    const questionLabel = document.getElementById('questionLabel');

    if (q.section) {
        sectionLabel.textContent = q.section_name;
        questionLabel.textContent = `Question ${q.question_number} of ${q.section_total}`;
    } else {
        sectionLabel.textContent = '';
        questionLabel.textContent = `Question ${q.question_number} of ${q.section_total}`;
    }
}


function renderAnswerArea(q, index) {
    const area = document.getElementById('answerArea');
    let html = '';

    if (q.type === 'mcq') {
        html = renderMCQ(q, index);
    } else if (q.type === 'msq') {
        html = renderMSQ(q, index);
    } else if (q.type === 'nat') {
        html = renderNAT(q, index);
    } else {
        html = '<p class="unknown-type">This question type is not supported.</p>';
    }

    area.innerHTML = html;

    // Re-render MathJax in options
    if (window.MathJax && MathJax.typesetPromise) {
        MathJax.typesetPromise([area]).catch(function(err) {});
    }
}


function renderMCQ(q, index) {
    const saved = answers[index];
    let html = '<div class="options-list mcq-options">';

    for (let i = 0; i < q.options.length; i++) {
        const opt = q.options[i];
        const checked = (saved !== undefined && saved !== null && parseInt(saved) === i) ? 'checked' : '';
        const selectedClass = checked ? 'option-selected' : '';

        html += `
            <label class="option-item ${selectedClass}" id="option-${index}-${i}">
                <input type="radio" name="mcq-${index}" value="${i}" ${checked}
                       onchange="onMCQChange(${index}, ${i})">
                <span class="option-label-text">${opt.label}.</span>
                <span class="option-content">${opt.html || escapeHtml(opt.text)}</span>
            </label>
        `;
    }

    html += '</div>';
    return html;
}


function renderMSQ(q, index) {
    const saved = answers[index] || [];
    let html = '<div class="options-list msq-options">';
    html += '<p class="msq-hint">Select one or more options (exact match required, no partial credit)</p>';

    for (let i = 0; i < q.options.length; i++) {
        const opt = q.options[i];
        const checked = saved.includes(i) ? 'checked' : '';
        const selectedClass = checked ? 'option-selected' : '';

        html += `
            <label class="option-item ${selectedClass}" id="option-${index}-${i}">
                <input type="checkbox" name="msq-${index}" value="${i}" ${checked}
                       onchange="onMSQChange(${index})">
                <span class="option-label-text">${opt.label}.</span>
                <span class="option-content">${opt.html || escapeHtml(opt.text)}</span>
            </label>
        `;
    }

    html += '</div>';
    return html;
}


function renderNAT(q, index) {
    const saved = answers[index] !== undefined ? answers[index] : '';

    return `
        <div class="nat-input-area">
            <p class="nat-hint">Enter a numerical answer (integers, decimals, or negative numbers)</p>
            <div class="nat-input-wrapper">
                <label for="nat-${index}" class="nat-label">Answer:</label>
                <input type="text" inputmode="decimal" id="nat-${index}" class="nat-input" value="${escapeHtml(String(saved))}"
                       placeholder="Enter your answer"
                       oninput="onNATChange(${index})"
                       onkeydown="natKeyFilter(event)">
            </div>
        </div>
    `;
}


// ──────────────────────────────────────────────────────────
// ANSWER CHANGE HANDLERS
// ──────────────────────────────────────────────────────────

function onMCQChange(index, optionIndex) {
    answers[index] = optionIndex;
    updateQuestionState(index, true);

    // Update visual selection
    document.querySelectorAll(`[id^="option-${index}-"]`).forEach(el => {
        el.classList.remove('option-selected');
    });
    const selected = document.getElementById(`option-${index}-${optionIndex}`);
    if (selected) selected.classList.add('option-selected');
}


function onMSQChange(index) {
    const checkboxes = document.querySelectorAll(`input[name="msq-${index}"]:checked`);
    const selected = Array.from(checkboxes).map(cb => parseInt(cb.value));
    answers[index] = selected.length > 0 ? selected : undefined;
    updateQuestionState(index, selected.length > 0);

    // Update visual selection
    document.querySelectorAll(`[id^="option-${index}-"]`).forEach(el => {
        const cb = el.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) {
            el.classList.add('option-selected');
        } else {
            el.classList.remove('option-selected');
        }
    });
}


function onNATChange(index) {
    const input = document.getElementById(`nat-${index}`);
    const val = input ? input.value.trim() : '';
    answers[index] = val !== '' ? val : undefined;
    updateQuestionState(index, val !== '');
}


function natKeyFilter(event) {
    // Allow: digits, decimal, minus, backspace, tab, arrows, delete
    const allowed = ['Backspace', 'Tab', 'ArrowLeft', 'ArrowRight', 'Delete', 'Home', 'End', '.', '-'];
    if (allowed.includes(event.key)) return;
    if (event.key >= '0' && event.key <= '9') return;
    // Allow Ctrl+A, Ctrl+C, Ctrl+V, etc.
    if (event.ctrlKey || event.metaKey) return;
    event.preventDefault();
}


// ──────────────────────────────────────────────────────────
// QUESTION STATE MANAGEMENT
// ──────────────────────────────────────────────────────────

function updateQuestionState(index, hasAnswer) {
    const current = questionStates[index];
    const isMarked = (current === 'marked' || current === 'answered_marked');

    if (hasAnswer) {
        questionStates[index] = isMarked ? 'answered_marked' : 'answered';
    } else {
        questionStates[index] = isMarked ? 'marked' : 'not_answered';
    }

    updatePalette();
}


function hasAnswer(index) {
    const a = answers[index];
    if (a === undefined || a === null) return false;
    if (Array.isArray(a) && a.length === 0) return false;
    if (typeof a === 'string' && a.trim() === '') return false;
    return true;
}


// ──────────────────────────────────────────────────────────
// NAVIGATION
// ──────────────────────────────────────────────────────────

function prevQuestion() {
    let nextIdx = currentIndex - 1;
    while (nextIdx >= 0 && EXAM_DATA.questions[nextIdx].deleted) {
        nextIdx--;
    }
    if (nextIdx >= 0) {
        loadQuestion(nextIdx);
    }
}


function saveAndNext() {
    const questions = EXAM_DATA.questions;
    let nextIdx = currentIndex + 1;
    while (nextIdx < questions.length && questions[nextIdx].deleted) {
        nextIdx++;
    }
    if (nextIdx < questions.length) {
        loadQuestion(nextIdx);
    }
}


function goToQuestion(index) {
    loadQuestion(index);
    if (window.innerWidth <= 768) {
        document.getElementById('examPalette').classList.remove('mobile-open');
    }
}


// ──────────────────────────────────────────────────────────
// CLEAR RESPONSE
// ──────────────────────────────────────────────────────────

function clearResponse() {
    const q = EXAM_DATA.questions[currentIndex];

    if (q.type === 'mcq') {
        const radios = document.querySelectorAll(`input[name="mcq-${currentIndex}"]`);
        radios.forEach(r => r.checked = false);
        document.querySelectorAll(`[id^="option-${currentIndex}-"]`).forEach(el => {
            el.classList.remove('option-selected');
        });
    } else if (q.type === 'msq') {
        const checkboxes = document.querySelectorAll(`input[name="msq-${currentIndex}"]`);
        checkboxes.forEach(cb => { cb.checked = false; });
        document.querySelectorAll(`[id^="option-${currentIndex}-"]`).forEach(el => {
            el.classList.remove('option-selected');
        });
    } else if (q.type === 'nat') {
        const input = document.getElementById(`nat-${currentIndex}`);
        if (input) input.value = '';
    }

    delete answers[currentIndex];
    const isMarked = (questionStates[currentIndex] === 'marked' || questionStates[currentIndex] === 'answered_marked');
    questionStates[currentIndex] = isMarked ? 'marked' : 'not_answered';
    updatePalette();
}


// ──────────────────────────────────────────────────────────
// BOOKMARK & MARK FOR REVIEW
// ──────────────────────────────────────────────────────────

function toggleBookmark() {
    bookmarks[currentIndex] = !bookmarks[currentIndex];
    updateBookmarkButton(currentIndex);
    updatePalette();
    
    // Save to server
    fetch(`/test/${EXAM_DATA.testId}/bookmark/${currentIndex}`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify({ bookmarked: bookmarks[currentIndex] })
    }).catch(() => {
        // Silently fail or revert
    });
}


function updateBookmarkButton(index) {
    const icon = document.getElementById('bookmarkIcon');
    const btn = document.getElementById('btnBookmark');
    if (bookmarks[index]) {
        icon.textContent = '★';
        btn.classList.add('active');
    } else {
        icon.textContent = '☆';
        btn.classList.remove('active');
    }
}


function toggleMarkForReview() {
    const state = questionStates[currentIndex];
    const answered = hasAnswer(currentIndex);

    if (state === 'marked' || state === 'answered_marked') {
        // Unmark
        questionStates[currentIndex] = answered ? 'answered' : 'not_answered';
    } else {
        // Mark
        questionStates[currentIndex] = answered ? 'answered_marked' : 'marked';
    }

    updateMarkReviewButton(currentIndex);
    updatePalette();
}


function updateMarkReviewButton(index) {
    const btn = document.getElementById('btnMarkReview');
    const state = questionStates[index];
    if (state === 'marked' || state === 'answered_marked') {
        btn.classList.add('active');
        btn.innerHTML = '🔖 Unmark Review';
    } else {
        btn.classList.remove('active');
        btn.innerHTML = '🔖 Mark for Review';
    }
}

function viewSnapshot() {
    const q = EXAM_DATA.questions[currentIndex];
    const url = `/snapshot/${EXAM_DATA.testId}#page=${q.index + 1}`;
    window.open(url, '_blank');
}


// ──────────────────────────────────────────────────────────
// QUESTION PALETTE
// ──────────────────────────────────────────────────────────

function buildPalette() {
    const grid = document.getElementById('paletteGrid');
    const questions = EXAM_DATA.questions;
    let html = '';
    let lastSection = null;

    for (let i = 0; i < questions.length; i++) {
        const q = questions[i];

        // Section separator
        if (q.section && q.section !== lastSection) {
            if (lastSection !== null) {
                html += '</div>'; // close previous section group
            }
            if (q.section === q.section_name) {
                html += `<div class="palette-section-label">${q.section}</div>`;
            } else {
                html += `<div class="palette-section-label">${q.section} - ${q.section_name}</div>`;
            }
            html += '<div class="palette-section-group">';
            lastSection = q.section;
        } else if (!q.section && lastSection === null && i === 0) {
            html += '<div class="palette-section-group">';
        }

        html += `
            <button class="palette-btn state-not-visited" id="palette-${i}"
                    onclick="goToQuestion(${i})"
                    title="Q${q.question_number}">
                ${q.question_number}
            </button>
        `;
    }

    html += '</div>'; // close last group
    grid.innerHTML = html;
}


function updatePalette() {
    const questions = EXAM_DATA.questions;

    let counts = {
        not_visited: 0,
        not_answered: 0,
        answered: 0,
        marked: 0,
        answered_marked: 0
    };

    for (let i = 0; i < questions.length; i++) {
        const btn = document.getElementById(`palette-${i}`);
        if (!btn) continue;
        
        if (questions[i].deleted) {
            btn.style.display = 'none';
            continue;
        }

        const state = questionStates[i] || 'not_visited';
        counts[state] = (counts[state] || 0) + 1;

        // Reset classes
        btn.className = 'palette-btn state-' + state;

        // Active question highlight
        if (i === currentIndex) {
            btn.classList.add('palette-active');
        }

        // Bookmark indicator
        if (bookmarks[i]) {
            btn.classList.add('palette-bookmarked');
        }
    }

    // Update summary
    const summary = document.getElementById('paletteSummary');
    summary.innerHTML = `
        <div class="summary-row"><span class="legend-dot dot-answered"></span> Answered: ${counts.answered + counts.answered_marked}</div>
        <div class="summary-row"><span class="legend-dot dot-not-answered"></span> Not Answered: ${counts.not_answered}</div>
        <div class="summary-row"><span class="legend-dot dot-marked"></span> Marked: ${counts.marked + counts.answered_marked}</div>
        <div class="summary-row"><span class="legend-dot dot-not-visited"></span> Not Visited: ${counts.not_visited}</div>
    `;
}


function togglePalette() {
    const palette = document.getElementById('examPalette');
    const toggle = document.getElementById('paletteToggle');
    
    if (window.innerWidth <= 768) {
        palette.classList.toggle('mobile-open');
        toggle.textContent = palette.classList.contains('mobile-open') ? '▲' : '▼';
    } else {
        palette.classList.toggle('collapsed');
        toggle.textContent = palette.classList.contains('collapsed') ? '▶' : '◀';
    }
}


// ──────────────────────────────────────────────────────────
// TIMER
// ──────────────────────────────────────────────────────────

function startTimer() {
    updateTimerDisplay();
    timerInterval = setInterval(function () {
        remainingSeconds--;
        if (remainingSeconds <= 0) {
            remainingSeconds = 0;
            clearInterval(timerInterval);
            autoSubmit();
        }
        updateTimerDisplay();
    }, 1000);
}


function updateTimerDisplay() {
    const display = document.getElementById('timerDisplay');
    if (!display) return;

    const h = Math.floor(remainingSeconds / 3600);
    const m = Math.floor((remainingSeconds % 3600) / 60);
    const s = remainingSeconds % 60;

    display.textContent =
        String(h).padStart(2, '0') + ':' +
        String(m).padStart(2, '0') + ':' +
        String(s).padStart(2, '0');

    // Visual warning when time is low
    const timer = document.getElementById('examTimer');
    if (remainingSeconds <= 300) {
        timer.classList.add('timer-warning');
    }
    if (remainingSeconds <= 60) {
        timer.classList.add('timer-critical');
    }
}


function syncTimer() {
    // Sync with server to prevent drift
    fetch(EXAM_DATA.timeUrl)
        .then(r => r.json())
        .then(data => {
            if (data.remaining !== undefined) {
                remainingSeconds = data.remaining;
                if (remainingSeconds <= 0) {
                    autoSubmit();
                }
            }
        })
        .catch(() => {}); // Fail silently
}


// ──────────────────────────────────────────────────────────
// SUBMIT
// ──────────────────────────────────────────────────────────

function confirmSubmit() {
    const questions = EXAM_DATA.questions;
    let answered = 0, unanswered = 0, marked = 0;

    for (let i = 0; i < questions.length; i++) {
        const state = questionStates[i] || 'not_visited';
        if (state === 'answered' || state === 'answered_marked') answered++;
        if (state === 'marked' || state === 'answered_marked') marked++;
        if (state === 'not_visited' || state === 'not_answered' || state === 'marked') unanswered++;
    }

    const msg = `Submit Test?\n\nAnswered: ${answered}\nUnanswered: ${unanswered}\nMarked for Review: ${marked}\n\nAre you sure you want to submit?`;
    if (confirm(msg)) {
        autoSubmit();
    }
}


function closeModal() {
    document.getElementById('submitModal').style.display = 'none';
}


function doSubmit() {
    closeModal();
    submitAnswers();
}


function autoSubmit() {
    // Time expired — auto submit
    clearInterval(timerInterval);
    clearInterval(autoSaveInterval);
    submitAnswers();
}


let isSubmitting = false;
function submitAnswers() {
    if (isSubmitting) return;
    isSubmitting = true;
    // Prepare answers for server
    const payload = {};
    for (const [idx, val] of Object.entries(answers)) {
        if (val !== undefined && val !== null) {
            payload[idx] = val;
        }
    }

    // Show loading state
    const submitBtn = document.getElementById('btnSubmit');
    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = '⏳ Submitting...';
    }

    fetch(EXAM_DATA.submitUrl, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify(payload)
    })
    .then(r => r.json())
    .then(data => {
        if (data.redirect) {
            window.location.href = data.redirect;
        } else {
            window.location.href = EXAM_DATA.resultUrl;
        }
    })
    .catch(err => {
        console.error('Submit error:', err);
        alert('Error submitting test. Please try again.');
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = '📤 Submit Test';
        }
    });
}


function autoSave() {
    const payload = {};
    for (const [idx, val] of Object.entries(answers)) {
        if (val !== undefined && val !== null) {
            payload[idx] = val;
        }
    }

    fetch(EXAM_DATA.saveUrl, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify(payload)
    }).catch(() => {}); // Fail silently
}


// ──────────────────────────────────────────────────────────
// UTILITIES
// ──────────────────────────────────────────────────────────

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}


function formatFraction(n) {
    // Display 0.3333 as "⅓", 0.6667 as "⅔"
    if (Math.abs(n - 1/3) < 0.01) return '⅓';
    if (Math.abs(n - 2/3) < 0.01) return '⅔';
    return n.toFixed(2);
}


// ──────────────────────────────────────────────────────────
// HOME PAGE — Search
// ──────────────────────────────────────────────────────────

function initSearch() {
    const input = document.getElementById('searchInput');
    if (!input) return;

    input.addEventListener('input', function () {
        const query = this.value.toLowerCase().trim();
        const cards = document.querySelectorAll('.test-card');
        const categories = document.querySelectorAll('.test-category');

        cards.forEach(card => {
            const title = card.dataset.title || '';
            card.style.display = title.includes(query) ? '' : 'none';
        });

        // Hide empty categories
        categories.forEach(cat => {
            const visibleCards = cat.querySelectorAll('.test-card:not([style*="display: none"])');
            cat.style.display = visibleCards.length > 0 ? '' : 'none';
        });
    });
}
