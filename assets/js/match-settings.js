// Settings page for the best skill matches' criteria. Groups of rules are
// combined with OR, the rules inside a group with AND. Each rule is a form in
// one flat formset; a rule's group is a number in its hidden "group" input.
//
// This script adds and removes rules and groups, and adapts each rule's
// operator and value inputs to the chosen field. The server validates every
// value again (tracker/match_criteria.py), so none of this is trusted.

const form = document.querySelector("[data-match-settings]");
if (form) init(form);

function init(form) {
  const config = JSON.parse(
    document.getElementById("match-criteria-config").textContent,
  );
  const total = form.querySelector('input[name$="-TOTAL_FORMS"]');
  const groupsBox = form.querySelector("[data-groups]");
  const ruleTemplate = form.querySelector("template[data-rule-template]");
  const groupTemplate = form.querySelector("template[data-group-template]");
  let nextGroup = Number(form.dataset.nextGroup);

  reveal(form);
  for (const row of form.querySelectorAll("[data-rule]")) syncValues(row);
  refresh();

  form.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const group = button.closest("[data-group]");
    switch (button.dataset.action) {
      case "add-rule":
        addRule(group).querySelector('[data-role="field"]').focus();
        break;
      case "add-group":
        addRule(addGroup()).querySelector('[data-role="field"]').focus();
        break;
      case "remove-rule":
        removeRule(button.closest("[data-rule]"));
        break;
      case "remove-group":
        for (const row of group.querySelectorAll("[data-rule]")) removeRule(row);
        break;
    }
  });

  form.addEventListener("change", (event) => {
    const row = event.target.closest("[data-rule]");
    if (!row) return;
    if (event.target.dataset.role === "field") adaptToField(row);
    if (event.target.dataset.role === "operator") syncValues(row);
  });

  function addGroup() {
    const html = groupTemplate.innerHTML.replaceAll("__group__", nextGroup++);
    groupsBox.insertAdjacentHTML("beforeend", html);
    reveal(groupsBox.lastElementChild);
    return groupsBox.lastElementChild;
  }

  // The buttons need this script, so the server sends them hidden.
  function reveal(root) {
    for (const button of root.querySelectorAll("button[hidden][data-action]")) {
      button.hidden = false;
    }
  }

  function addRule(group) {
    const html = ruleTemplate.innerHTML.replaceAll("__prefix__", total.value);
    total.value = Number(total.value) + 1;
    const rows = group.querySelector("[data-rows]");
    rows.insertAdjacentHTML("beforeend", html);
    const row = rows.lastElementChild;
    row.querySelector('input[name$="-group"]').value = group.dataset.group;
    row.dataset.kind = "";
    adaptToField(row);
    refresh();
    return row;
  }

  // Rules are only hidden and flagged for deletion, so the formset's numbering
  // stays whole.
  function removeRule(row) {
    row.querySelector('input[type="checkbox"][name$="-DELETE"]').checked = true;
    row.hidden = true;
    refresh();
  }

  // Show "or" between the groups still in use, and "where"/"and" on their rules.
  function refresh() {
    let firstGroup = true;
    for (const group of groupsBox.querySelectorAll("[data-group]")) {
      const rows = [...group.querySelectorAll("[data-rule]")].filter(
        (row) => !row.hidden,
      );
      group.hidden = rows.length === 0;
      if (group.hidden) continue;
      group.querySelector('[data-role="or"]').hidden = firstGroup;
      firstGroup = false;
      rows.forEach((row, index) => {
        row.querySelector('[data-role="joiner"]').textContent =
          index === 0 ? "Where" : "and";
      });
    }
  }

  // A different field: offer the operators that suit it, and fit the value.
  function adaptToField(row) {
    const field = config.fields[select(row, "field").value];
    const operator = select(row, "operator");
    const previous = operator.value;
    operator.replaceChildren(
      ...config.operators[field.kind].map(
        ({ value, label }) => new Option(label, value),
      ),
    );
    if ([...operator.options].some((option) => option.value === previous)) {
      operator.value = previous;
    }
    if (row.dataset.kind !== field.kind) {
      if (row.dataset.kind) {
        for (const role of ["value", "value2"]) input(row, role).value = "";
      }
      row.dataset.kind = field.kind;
    }
    const hint = row.querySelector('[data-role="hint"]');
    hint.textContent = field.hint;
    hint.hidden = !field.hint;
    syncValues(row);
  }

  // A different operator or field: show the value inputs it needs.
  function syncValues(row) {
    const field = config.fields[select(row, "field").value];
    const operator = config.operators[field.kind].find(
      (option) => option.value === select(row, "operator").value,
    );
    const arity = operator ? operator.arity : "one";
    const type = field.kind === "date" ? "date" : "text";
    row.querySelector('[data-role="value-box"]').hidden = arity === "none";
    row.querySelector('[data-role="value2-box"]').hidden = arity !== "range";
    const value = input(row, "value");
    for (const box of [value, input(row, "value2")]) box.type = type;
    value.placeholder = placeholder(field, arity);
    if (field.kind === "choice") {
      value.setAttribute("list", `match-choices-${select(row, "field").value}`);
    } else {
      value.removeAttribute("list");
    }
  }

  function placeholder(field, arity) {
    if (field.kind === "date") return "";
    if (arity === "range") return "from";
    if (field.kind === "choice") {
      const labels = field.choices.map((choice) => choice.label);
      return arity === "list" ? labels.join(", ") : labels.join(" / ");
    }
    if (field.kind === "number") return "e.g. 150000 or 150k";
    return arity === "list" ? "Comma separated, e.g. USA, United States" : "e.g. Pittsburgh";
  }

  function select(row, role) {
    return row.querySelector(`select[data-role="${role}"]`);
  }

  function input(row, role) {
    return row.querySelector(`input[data-role="${role}"]`);
  }
}
