// Asks for the fields a newly drawn feature needs before it can be saved
// (e.g. a study area's label and project). Not a copy of the admin form, only
// what the map's create flow needs. Resolves null on cancel.
//
// A native <dialog> opened with showModal(): the browser keeps focus inside
// it, Esc cancels it, and Enter in a text field submits the form.
//
// Field options: name, label, type ('text' | 'select'), options (for
// selects), maxLength, required (default true).
export function promptForFields(title, fields) {
  return new Promise((resolve) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'edit-modal';
    const titleId = `edit-modal-title-${Date.now()}`;
    dialog.setAttribute('aria-labelledby', titleId);

    const form = document.createElement('form');
    form.method = 'dialog';
    form.noValidate = true; // our own messages, not the browser's bubbles

    const heading = document.createElement('h3');
    heading.id = titleId;
    heading.textContent = title;
    form.append(heading);

    const inputs = {};
    const errors = {};
    fields.forEach((field, i) => {
      const required = field.required !== false;
      const inputId = `${titleId}-f${i}`;
      const wrap = document.createElement('div');
      wrap.className = 'edit-modal-field';

      const label = document.createElement('label');
      label.htmlFor = inputId;
      label.textContent = field.label;
      if (required) {
        const mark = document.createElement('span');
        mark.className = 'edit-modal-required';
        mark.textContent = ' *';
        mark.setAttribute('aria-hidden', 'true');
        label.append(mark);
      }

      let input;
      if (field.type === 'select') {
        input = document.createElement('select');
        field.options.forEach((opt) => {
          const option = document.createElement('option');
          option.value = opt.value;
          option.textContent = opt.label;
          input.append(option);
        });
      } else {
        input = document.createElement('input');
        input.type = 'text';
        if (field.maxLength) input.maxLength = field.maxLength;
      }
      input.id = inputId;
      input.required = required;

      const error = document.createElement('div');
      error.className = 'edit-modal-error';
      error.id = `${inputId}-error`;
      error.hidden = true;

      wrap.append(label, input, error);
      form.append(wrap);
      inputs[field.name] = input;
      errors[field.name] = error;

      input.addEventListener('input', () => setError(field.name, ''));
    });

    const note = document.createElement('p');
    note.className = 'edit-modal-note';
    note.textContent = fields.some((f) => f.required !== false) ? '* required' : '';

    const actions = document.createElement('div');
    actions.className = 'edit-modal-actions';
    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.textContent = 'Cancel';
    const saveBtn = document.createElement('button');
    saveBtn.type = 'submit';
    saveBtn.className = 'edit-modal-save';
    saveBtn.textContent = 'Save';
    actions.append(cancelBtn, saveBtn);
    form.append(note, actions);
    dialog.append(form);

    function setError(name, message) {
      const input = inputs[name];
      const error = errors[name];
      error.textContent = message;
      error.hidden = !message;
      if (message) {
        input.setAttribute('aria-invalid', 'true');
        input.setAttribute('aria-describedby', error.id);
      } else {
        input.removeAttribute('aria-invalid');
        input.removeAttribute('aria-describedby');
      }
    }

    let settled = false;
    function finish(value) {
      if (settled) return;
      settled = true;
      dialog.close();
      dialog.remove();
      resolve(value);
    }

    cancelBtn.addEventListener('click', () => finish(null));
    // Esc fires "cancel"; the dialog would close itself, finish() does it.
    dialog.addEventListener('cancel', (evt) => {
      evt.preventDefault();
      finish(null);
    });

    form.addEventListener('submit', (evt) => {
      evt.preventDefault();
      const values = {};
      let firstInvalid = null;
      for (const field of fields) {
        const raw = inputs[field.name].value.trim();
        if (field.required !== false && !raw) {
          setError(field.name, `${field.label} is required.`);
          firstInvalid ??= inputs[field.name];
          continue;
        }
        values[field.name] = field.type === 'select' ? Number(raw) || raw : raw;
      }
      if (firstInvalid) {
        firstInvalid.focus();
        return;
      }
      finish(values);
    });

    // In fullscreen, only children of the fullscreen element are visible.
    (document.fullscreenElement ?? document.body).append(dialog);
    dialog.showModal();
    (inputs[fields[0]?.name] ?? cancelBtn).focus();
  });
}
