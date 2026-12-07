document.querySelectorAll('.date-picker').forEach((input) => {
  flatpickr(input, {dateFormat: 'Y-m-d', maxDate: 'today', allowInput: true, disableMobile: true});
});
const password = document.querySelector('#password');
if (password) password.addEventListener('input', () => {
  const v = password.value;
  const score = [v.length >= 10, /[A-Z]/.test(v), /[a-z]/.test(v), /\d/.test(v) && /[^A-Za-z0-9]/.test(v)].filter(Boolean).length;
  document.querySelectorAll('.password-meter i').forEach((bar, i) => bar.classList.toggle('active', i < score));
});

// Accessible visibility toggles for password fields.
document.querySelectorAll('.password-toggle').forEach((button) => {
  button.addEventListener('click', () => {
    const input = document.getElementById(button.dataset.target);
    const showing = input.type === 'password';
    input.type = showing ? 'text' : 'password';
    const label = showing ? 'Hide password' : 'Show password';
    button.setAttribute('aria-label', label);
    button.setAttribute('title', label);
  });
});
