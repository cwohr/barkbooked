// Confirmation dialogs for anything that deletes or removes data.
// Usage: add  data-confirm="Your question here"  to a <form>.
// When the form is submitted, the browser asks first; Cancel stops the submit.
document.addEventListener("submit", function (event) {
  var message = event.target.getAttribute("data-confirm");
  if (message && !window.confirm(message)) {
    event.preventDefault(); // user clicked Cancel, so the form never gets sent
  }
});
