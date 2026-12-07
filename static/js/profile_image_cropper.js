(() => {
  const form = document.querySelector("[data-profile-image-form]");
  if (!form) return;

  const fileInput = form.querySelector('input[type="file"]');
  const editor = form.querySelector("[data-profile-image-editor]");
  const stage = form.querySelector("[data-profile-crop-stage]");
  const preview = form.querySelector("[data-profile-crop-image]");
  const zoomInput = form.querySelector("[data-profile-crop-zoom]");
  const status = form.querySelector("[data-profile-crop-status]");
  if (!fileInput || !editor || !stage || !preview || !zoomInput || !status) return;

  let selectedImage = null;
  let objectUrl = null;
  let baseScale = 1;
  let zoom = 1;
  let left = 0;
  let top = 0;
  let stageSize = 0;
  let dragStart = null;
  let imageLoading = false;

  const clampPosition = () => {
    const scale = baseScale * zoom;
    const width = selectedImage.naturalWidth * scale;
    const height = selectedImage.naturalHeight * scale;
    left = Math.min(0, Math.max(stageSize - width, left));
    top = Math.min(0, Math.max(stageSize - height, top));
  };

  const renderCrop = (center = false) => {
    if (!selectedImage) return;
    stageSize = stage.clientWidth;
    if (!stageSize) return;

    baseScale = Math.max(
      stageSize / selectedImage.naturalWidth,
      stageSize / selectedImage.naturalHeight,
    );
    const scale = baseScale * zoom;
    if (center) {
      left = (stageSize - selectedImage.naturalWidth * scale) / 2;
      top = (stageSize - selectedImage.naturalHeight * scale) / 2;
    }
    clampPosition();
    preview.style.width = `${selectedImage.naturalWidth * scale}px`;
    preview.style.height = `${selectedImage.naturalHeight * scale}px`;
    preview.style.left = `${left}px`;
    preview.style.top = `${top}px`;
  };

  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = null;
      preview.removeAttribute("src");
      editor.hidden = true;
      selectedImage = null;
      imageLoading = false;
      status.textContent = "";
      return;
    }

    if (objectUrl) URL.revokeObjectURL(objectUrl);
    preview.removeAttribute("src");
    objectUrl = URL.createObjectURL(file);
    const imageUrl = objectUrl;
    const image = new Image();
    image.onload = () => {
      if (objectUrl !== imageUrl) return;
      selectedImage = image;
      preview.src = imageUrl;
      imageLoading = false;
      zoom = 1;
      zoomInput.value = "1";
      editor.hidden = false;
      status.textContent = "";
      renderCrop(true);
    };
    image.onerror = () => {
      if (objectUrl !== imageUrl) return;
      selectedImage = null;
      imageLoading = false;
      editor.hidden = false;
      status.textContent = "This image could not be opened. Please choose another file.";
    };
    imageLoading = true;
    selectedImage = null;
    editor.hidden = false;
    status.textContent = "Loading image...";
    image.src = objectUrl;
  });

  zoomInput.addEventListener("input", () => {
    if (!selectedImage) return;
    const centerX = stageSize / 2;
    const centerY = stageSize / 2;
    const focusX = (centerX - left) / (baseScale * zoom);
    const focusY = (centerY - top) / (baseScale * zoom);
    zoom = Number(zoomInput.value);
    left = centerX - focusX * baseScale * zoom;
    top = centerY - focusY * baseScale * zoom;
    renderCrop();
  });

  stage.addEventListener("pointerdown", (event) => {
    if (!selectedImage) return;
    dragStart = { x: event.clientX, y: event.clientY, left, top };
    stage.setPointerCapture(event.pointerId);
  });

  stage.addEventListener("pointermove", (event) => {
    if (!dragStart) return;
    left = dragStart.left + event.clientX - dragStart.x;
    top = dragStart.top + event.clientY - dragStart.y;
    renderCrop();
  });

  const finishDrag = () => {
    dragStart = null;
  };
  stage.addEventListener("pointerup", finishDrag);
  stage.addEventListener("pointercancel", finishDrag);
  window.addEventListener("resize", () => renderCrop());

  form.addEventListener("submit", (event) => {
    if (!fileInput.files || !fileInput.files.length) return;
    if (imageLoading || !selectedImage) {
      event.preventDefault();
      status.textContent = imageLoading
        ? "Please wait for the image to load."
        : "Choose a valid image before saving.";
      return;
    }
    event.preventDefault();

    const scale = baseScale * zoom;
    const sourceX = -left / scale;
    const sourceY = -top / scale;
    const sourceSize = stageSize / scale;
    const canvas = document.createElement("canvas");
    canvas.width = 512;
    canvas.height = 512;
    const context = canvas.getContext("2d");
    if (!context) {
      status.textContent = "Unable to prepare the cropped picture. Please try again.";
      return;
    }

    context.drawImage(
      selectedImage,
      sourceX,
      sourceY,
      sourceSize,
      sourceSize,
      0,
      0,
      canvas.width,
      canvas.height,
    );
    canvas.toBlob((blob) => {
      if (!blob) {
        status.textContent = "Unable to prepare the cropped picture. Please try again.";
        return;
      }

      const originalName = fileInput.files[0].name.replace(/\.[^.]+$/, "");
      const croppedFile = new File([blob], `${originalName}-cropped.jpg`, {
        type: "image/jpeg",
        lastModified: Date.now(),
      });
      const transfer = new DataTransfer();
      transfer.items.add(croppedFile);
      fileInput.files = transfer.files;
      HTMLFormElement.prototype.submit.call(form);
    }, "image/jpeg", 0.9);
  });
})();
