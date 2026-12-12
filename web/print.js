"use strict";

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-print], #print-btn").forEach((btn) => {
    btn.addEventListener("click", () => window.print());
  });
});
