
// User Profile Dropdown
  const userProfile = document.querySelector(".user-profile");
  const profileDropdown = document.querySelector(".profile-dropdown");
  userProfile.addEventListener("click", (e) => {
    e.stopPropagation();
    profileDropdown.classList.toggle("show");
  });

  document.addEventListener("click", () => {
    profileDropdown.classList.remove("show");
  });

  // Mobile Menu Toggle
  const mobileMenuBtn = document.querySelector(".mobile-menu-btn");
  const navLinks = document.querySelector(".nav-links");
  const userActions = document.querySelector(".user-actions");

  mobileMenuBtn.addEventListener("click", () => {
    navLinks.classList.toggle("show");
    userActions.classList.toggle("show");
  });

  // Modal Functions
  const modalOverlay = document.getElementById("recordModal");
  const modalClose = document.querySelector(".modal-close");
  const actionBtns = document.querySelectorAll(".action-btn");

  actionBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      modalOverlay.classList.add("show");
    });
  });

  modalClose.addEventListener("click", () => {
    modalOverlay.classList.remove("show");
  });

  modalOverlay.addEventListener("click", (e) => {
    if (e.target === modalOverlay) {
      modalOverlay.classList.remove("show");
    }
  });

  // Toast Notifications
  const toasts = document.querySelectorAll(".toast");
  const toastCloseButtons = document.querySelectorAll(".toast-close");

  // Show toast example (would be triggered by events)
  setTimeout(() => {
    toasts[0].classList.add("show");

    // Auto-dismiss after 5 seconds
    setTimeout(() => {
      toasts[0].classList.remove("show");
    }, 5000);
  }, 2000);

  // Close button for toasts
  toastCloseButtons.forEach((btn, index) => {
    btn.addEventListener("click", () => {
      toasts[index].classList.remove("show");
    });
  });

