const hint = 'Переключите раскладку на английскую';

export function validatePasswordInput(input) {
  const valid = !/[^ -~]/.test(input.value);
  const error = document.getElementById(input.id + '-layout');
  error.hidden = valid;
  error.textContent = valid ? '' : hint;
  input.setAttribute('aria-invalid', String(!valid));
  return valid;
}

export function validatePasswords(container) {
  return Array.from(container.querySelectorAll('input[type=password]'), validatePasswordInput).every(Boolean);
}

document.addEventListener('input', event => {
  if (event.target.matches('#login-password, #factor-code[type=password], #cp-old, #cp-new, #cp-new2, #recovery-password')) {
    validatePasswordInput(event.target);
  }
});
