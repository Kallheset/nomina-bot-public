function dismissToast(toast) {
  toast.remove();
}

function initializeToast(toast) {
  if (toast.dataset.toastInitialized === "true") return;
  toast.dataset.toastInitialized = "true";

  const closeButton = toast.querySelector('[data-toast-close]');
  if (closeButton) {
    closeButton.addEventListener("click", () => dismissToast(toast));
  }

  setTimeout(() => dismissToast(toast), 5000);
}

function initializeToasts(root = document) {
  root.querySelectorAll('[data-toast]').forEach((toast) => {
    initializeToast(toast);
  });
}

document.addEventListener("DOMContentLoaded", () => initializeToasts());

document.body.addEventListener('htmx:load', function(evt) { initializeToasts(evt.detail.elt); });

