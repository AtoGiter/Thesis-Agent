import { el } from "./el.js";

function labelled(row, key, text, control) {
  const id = "f" + row.key + "-" + key;
  control.id = id;
  const label = el("label", null, text);
  label.htmlFor = id;
  const wrap = el("div", "fe-item " + key);
  wrap.append(label, control);
  return wrap;
}

function textInput(row, key, onEdit) {
  const input = el("input");
  input.type = "text";
  input.value = row[key];
  input.dataset.key = row.key; input.dataset.control = key;
  input.addEventListener("input", () => { row[key] = input.value; onEdit(); });
  return input;
}

// One editable field. `row` is a plain object ({key, name, label, group, question, hint, enabled, isNew});
// edits write straight into it and call onEdit(). Up/Down/Remove call back; the view re-renders.
export function fieldEditorRow(row, { index, count, onEdit, onMove, onRemove }) {
  const li = el("li", "field-row");
  li.dataset.name = row.name;
  li.setAttribute("role", "group");
  const title = el("h3", "fe-title", row.label || row.name || "New field");
  title.id = "f" + row.key + "-title";
  li.setAttribute("aria-labelledby", title.id);

  const name = textInput(row, "name", onEdit);
  if (!row.isNew) { name.readOnly = true; name.title = "The name of a saved field cannot change"; }
  const question = el("textarea");
  question.rows = 3; question.value = row.question;
  question.dataset.key = row.key; question.dataset.control = "question";
  question.addEventListener("input", () => { row.question = question.value; onEdit(); });

  const enabled = el("input");
  enabled.type = "checkbox"; enabled.checked = row.enabled;
  enabled.dataset.key = row.key; enabled.dataset.control = "enabled";
  enabled.addEventListener("change", () => { row.enabled = enabled.checked; onEdit(); });
  const enabledLabel = el("div", "fe-item enabled");
  const l = el("label", null, "Enabled");
  enabled.id = "f" + row.key + "-enabled"; l.htmlFor = enabled.id;
  enabledLabel.append(enabled, l);

  const actions = el("div", "fe-actions");
  const label = row.name || "new field";
  const mk = (action, text, disabled, fn) => {
    const b = el("button", null, text);
    b.type = "button"; b.dataset.key = row.key; b.dataset.control = action;
    b.setAttribute("aria-label", text + " " + label);
    b.disabled = disabled;
    b.addEventListener("click", fn);
    return b;
  };
  actions.append(mk("up", "Up", index === 0, () => onMove(row, -1)), mk("down", "Down", index === count - 1, () => onMove(row, 1)));
  if (row.isNew) actions.append(mk("remove", "Remove", false, () => onRemove(row)));

  const grid = el("div", "fe-grid");
  grid.append(labelled(row, "name", "Name", name), labelled(row, "label", "Label", textInput(row, "label", onEdit)),
    labelled(row, "group", "Group", textInput(row, "group", onEdit)));
  const q = labelled(row, "question", "Question", question); q.classList.add("wide");
  const h = labelled(row, "hint", "Hint (optional)", textInput(row, "hint", onEdit)); h.classList.add("wide");
  grid.append(q, h);
  li.append(title, grid, enabledLabel, actions);
  return li;
}
