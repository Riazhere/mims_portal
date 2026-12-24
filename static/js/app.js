// Small helpers. The app's rules are all checked on the server, not here.

// 1. Show the toast messages created by Flask
document.querySelectorAll(".toast").forEach((el) => new bootstrap.Toast(el, { delay: 4000 }).show());

// 2. "Are you sure?" box before any form that has data-confirm
const modalElement = document.getElementById("confirmModal");
let formToDelete = null;
document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    formToDelete = form;
    document.getElementById("confirmText").textContent = form.dataset.confirm;
    bootstrap.Modal.getOrCreateInstance(modalElement).show();
  });
});
// form.submit() skips the "submit" event, so the box does not open again
document.getElementById("confirmYes").addEventListener("click", () => formToDelete.submit());

// 3. Choosing a date opens it straight away
document.querySelectorAll("[data-auto-submit]").forEach((input) => {
  input.addEventListener("change", () => input.value && input.form.requestSubmit());
});

// 4. Warn before leaving a page with unsaved attendance or marks
let unsaved = false;
document.querySelectorAll("form[data-warn-unsaved]").forEach((form) => {
  form.addEventListener("input", () => (unsaved = true));
  form.addEventListener("change", () => (unsaved = true));
  form.addEventListener("submit", () => (unsaved = false));
});
window.addEventListener("beforeunload", (event) => {
  if (unsaved) event.preventDefault();
});

// 5. "Mark All Present" and the live counter
const counter = document.getElementById("counter");
function updateCounter() {
  if (!counter) return;
  const count = (value) => document.querySelectorAll(`.btn-check[value="${value}"]:checked`).length;
  const total = document.querySelectorAll(".status-group").length;
  const [p, a, l] = ["Present", "Absent", "Leave"].map(count);
  counter.textContent = `Present ${p} · Absent ${a} · Leave ${l} · Unmarked ${total - p - a - l}`;
}
document.querySelectorAll("[data-mark-all]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll(`.btn-check[value="${button.dataset.markAll}"]`)
      .forEach((radio) => (radio.checked = true));
    unsaved = true;
    updateCounter();
  });
});
document.addEventListener("change", updateCounter);
updateCounter();

// 6. Import screen: show only the boxes that fit the chosen column type
function showColumnBoxes(select) {
  const row = select.closest(".row");
  row.querySelector('[data-for="date"]').classList.toggle("d-none", select.value !== "date");
  row.querySelector('[data-for="test"]').classList.toggle(
    "d-none", !["Quiz", "Assignment", "Midterm"].includes(select.value));
}
document.querySelectorAll("[data-role]").forEach((select) => {
  showColumnBoxes(select);
  select.addEventListener("change", () => showColumnBoxes(select));
  // After any change you must press Check again before importing
  select.form.addEventListener("input", () => document.getElementById("importButton")?.remove());
});

// 7. Only offer instructors assigned to the selected student class
const studentClass = document.querySelector("[data-student-class]");
const studentInstructor = document.querySelector("[data-student-instructor]");
if (studentClass && studentInstructor) {
  const instructorOptions = [...studentInstructor.options].filter((option) => option.value);
  const updateInstructors = () => {
    const classId = studentClass.value;
    let selectedIsValid = false;
    instructorOptions.forEach((option) => {
      const available = option.dataset.classIds.split(",").includes(classId);
      option.hidden = !available;
      option.disabled = !available;
      if (option.selected && available) selectedIsValid = true;
    });
    if (!selectedIsValid) studentInstructor.value = "";
  };
  studentClass.addEventListener("change", updateInstructors);
  updateInstructors();
}
