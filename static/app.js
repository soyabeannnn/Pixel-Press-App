const form = document.getElementById("upload");
const file = form.elements.image;
const button = document.getElementById("submit");

const stage = document.getElementById("stage");
const preview = document.getElementById("preview");
const picture = preview.querySelector("img");
const show = (id, text) => { document.getElementById(id).textContent = text; };
let address = null;

// Shows the output size and watermark before anything is uploaded.
function describe() {
  show("mark", form.elements.watermark.value);
  if (preview.hidden) return;
  const { naturalWidth: width, naturalHeight: height } = picture;
  const wanted = Number(form.elements.width.value) || width;
  const output = Math.min(wanted, width);
  show("info-from", `${width} × ${height}`);
  show("info-to", `Output ${output} × ${Math.max(1, Math.round((height * output) / width))}`);
}

function clearPreview() {
  preview.hidden = true;
  document.getElementById("prompt").hidden = false;
  ["info-name", "info-size", "info-from", "info-to"].forEach((id) => show(id, ""));
}

file.addEventListener("change", () => {
  const chosen = file.files[0];
  clearPreview();
  if (address) URL.revokeObjectURL(address);
  address = null;
  const tooBig = chosen && chosen.size > Number(file.dataset.max);
  file.setCustomValidity(tooBig ? "This image is larger than 10 MB." : "");
  file.reportValidity();
  if (!chosen) return;
  show("info-name", chosen.name);
  show("info-size", chosen.size < 1048576 ? `${Math.ceil(chosen.size / 1024)} KB`
                                          : `${(chosen.size / 1048576).toFixed(1)} MB`);
  address = URL.createObjectURL(chosen);
  picture.src = address;
});

picture.addEventListener("load", () => {
  preview.hidden = false;
  document.getElementById("prompt").hidden = true;
  describe();
});
form.addEventListener("input", describe);
["dragenter", "dragover"].forEach((name) => stage.addEventListener(name, () => stage.classList.add("over")));
["dragleave", "drop"].forEach((name) => stage.addEventListener(name, () => stage.classList.remove("over")));

form.addEventListener("submit", () => {
  button.disabled = true;
  stage.classList.add("working");
  button.textContent = "Uploading and processing…";
});

// Coming back with the browser's Back button must not leave the form stuck.
window.addEventListener("pageshow", () => {
  button.disabled = false;
  stage.classList.remove("working");
  button.textContent = "Process image";
});

document.querySelectorAll("form[data-confirm]").forEach((element) =>
  element.addEventListener("submit", (event) => {
    if (!confirm(element.dataset.confirm)) event.preventDefault();
  }));
