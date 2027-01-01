const form = document.getElementById("upload");
const file = form.elements.image;
const button = document.getElementById("submit");

file.addEventListener("change", () => {
  const tooBig = file.files[0] && file.files[0].size > Number(file.dataset.max);
  file.setCustomValidity(tooBig ? "This image is larger than 10 MB." : "");
  file.reportValidity();
});

form.addEventListener("submit", () => {
  button.disabled = true;
  button.textContent = "Uploading and processing…";
});

// Coming back with the browser's Back button must not leave the form stuck.
window.addEventListener("pageshow", () => {
  button.disabled = false;
  button.textContent = "Process image";
});

document.querySelectorAll("form[data-confirm]").forEach((element) =>
  element.addEventListener("submit", (event) => {
    if (!confirm(element.dataset.confirm)) event.preventDefault();
  }));
