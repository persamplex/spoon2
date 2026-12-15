import { mountDetection } from "./ai-detection.js";
import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";
import { createCardList } from "../../shared/components/cards.js";

const errors = {
  choice_changed:"Saved steps changed. Reopen this menu and run detection again.",
  invalid_steps:"Use click(\"selector\") or click(\"selector\", \"label\") on each line.",
  invalid_name:"Enter a name of up to 64 characters.",
  reserved_name:"Default is reserved for the current site setting.",
  duplicate_choice:"That name is already saved.",
  choice_limit:"You can save up to 64 options.",
  option_missing:"A step was unavailable or ambiguous. Check the menu and try recording again.",
  offline:"Connect your device first.",
  thinking_unavailable: "The model list is covering the Thinking control. Close the menu and try again.",
  browser_busy:"Another action is using this browser.",
  ambiguous_selector:"Could not identify a unique menu option. Try adding steps manually.",
  menu_timeout:"Recording timed out. Choose an option within 45 seconds.",
};

function parseSteps(source) {
  try {
    return source.trim().split(/\n+/).map(line => {
      const match = line.trim().match(/^click\((.*)\);?$/);
      const args = JSON.parse("[" + match[1] + "]");
      if (!args.length || args.length > 2 || args.some(arg => typeof arg !== "string" || !arg.trim())) throw Error();
      document.createDocumentFragment().querySelector(args[0]);
      return args;
    });
  } catch { throw Error("invalid_steps"); }
}

export function mountChoices(root, request) {
  const dialog = root.querySelector("#choice-editor");
  const get = selector => dialog.querySelector(selector);
  const library = get("[data-library]"), review = get("[data-review]"), form = get("form");
  const exit = get("[data-exit]"), progress = get("[data-progress]");
  const title = get("h2"), remove = get("[data-delete]");
  const {title:name, source} = form.elements;
  const notify = createNotificationCenter(dialog);
  let url, kind, previous, operation, items = [];
  const render = createCardList(get("ul"), {
    key: item => item.name,
    create: () => root.querySelector("#rule-template").content.firstElementChild.cloneNode(true),
    update(row, item) {
      row.querySelector("strong").textContent = item.name;
      row.querySelector("small").textContent = item.steps.length === 1 ? "1 step" : item.steps.length + " steps";
      row.querySelector("button").onclick = () => edit(item);
    },
  });

  function show(view, heading) {
    for (const screen of [library, review, form]) screen.hidden = screen !== view;
    title.textContent = heading || (kind === "models" ? "Models" : "Thinking");
    exit.textContent = !view ? "Cancel" : view === library ? "Close" : "Back";
    dialog.scrollTop = 0;
  }
  function display(result) {
    get("[data-options]").replaceChildren();
    items = result.items;
    render(items);
    const levels = get("[data-efforts]");
    levels.hidden = kind !== "thinking" || !items.length;
    const grid = levels.querySelector("div");
    grid.replaceChildren();
    if (!levels.hidden) for (const level of ["low","medium","high"]) {
      const label = document.createElement("label");
      const select = document.createElement("select");
      select.add(new Option("Auto",""));
      for (const item of items) select.add(new Option(item.name,item.name));
      select.value = result.mapping?.[level] || "";
      select.onchange = () => run("map",{level,name:select.value || null},display);
      label.append(level[0].toUpperCase()+level.slice(1),select);
      grid.append(label);
    }
    show(library);
  }
  function edit(item) {
    previous = item?.name;
    remove.hidden = !item;
    remove.textContent = "Delete";
    name.value = previous || "";
    source.value = item?.steps.map(args => "click(" + JSON.stringify(args).slice(1,-1) + ");").join("\n") || "";
    show(form, (item ? "Edit " : "Add ") + (kind === "models" ? "model" : "thinking level"));
    name.focus();
  }
  function reviewMenu(result, refresh = false) {
    const saved = new Map(items.map(item => [item.name.toLowerCase(), item]));
    const seen = new Set();
    const options = get("[data-options]");
    options.replaceChildren();
    for (const item of result.items) {
      const key = item.name.toLowerCase();
      const existing = saved.get(key);
      if (seen.has(key) || (existing && (!refresh ||
          JSON.stringify(existing.steps) === JSON.stringify(item.steps)))) continue;
      seen.add(key);
      const label = document.createElement("label"), box = document.createElement("input");
      box.type = "checkbox";
      box.checked = !existing;
      box.value = JSON.stringify(existing ? {...item,name:existing.name,replaceSteps:existing.steps} : item);
      label.append(box, existing ? existing.name + " · Update saved steps" : item.name);
      options.append(label);
    }
    if (!options.childElementCount) {
      show(library);
      return notify("No new options found.", "info");
    }
    show(review, "Review options");
  }
  async function run(action, fields, done) {
    if (operation) return;
    const task = operation = new AbortController();
    const recording = action === "record";
    if (recording) {
      show(null, "Record menu");
      progress.hidden = false;
      progress.textContent = "Opening the site on your device…";
    }
    for (const screen of [library, review, form]) screen.inert = true;
    try {
      const result = await request("choice-" + action, url, {kind, ...fields}, recording ? 67000 : 28000,
        task.signal, () => {
          progress.textContent = "On the connected device, open the " +
            (kind === "models" ? "model menu and choose an option" : "thinking menu and move the slider or choose a level") + " within 45 seconds.";
        });
      if (!task.signal.aborted) done(result);
    } catch (error) {
      if (task.signal.aborted) return;
      if (recording) show(library);
      notify(errors[error.message] || "Could not complete the request. Try again.", "error");
    } finally {
      if (task === operation) reset();
    }
  }
  function reset() {
    operation?.abort();
    operation = null;
    progress.hidden = true;
    for (const screen of [library, review, form]) screen.inert = false;
  }
  function submit(test) {
    try {
      const steps = parseSteps(source.value);
      if (test) return run("test", {steps}, () => notify("Menu clicks completed. Check the selected option on your device.", "success"));
      return run("save", {previous, items:[{name:name.value.trim(), steps}]}, display);
    } catch { notify(errors.invalid_steps, "error"); }
  }

  for (const tile of root.querySelectorAll("[data-choices]")) {
    tile.onclick = () => {
      kind = tile.dataset.choices;
      display({items:[]});
      dialog.showModal();
      run("list", {}, display);
    };
  }
  exit.onclick = () => {
    reset();
    if (library.hidden) show(library);
    else dialog.close();
  };
  dialog.onclose = () => {
    reset();
    get("[data-options]").replaceChildren();
    form.reset();
  };
  mountDetection(dialog, request, () => ({url, kind}), result => reviewMenu(result, true), notify);
  get("[data-record]").onclick = () => run("record", {}, reviewMenu);
  get("[data-import]").onclick = () => {
    const selected = [...review.querySelectorAll("input:checked")].map(box => JSON.parse(box.value));
    if (!selected.length) return notify("Select at least one option.", "info");
    run("save", {items:selected}, display);
  };
  get("[data-add]").onclick = () => edit();
  get("[data-test]").onclick = () => submit(true);
  form.onsubmit = event => { event.preventDefault(); submit(false); };
  remove.onclick = () => {
    if (remove.textContent === "Delete") remove.textContent = "Confirm delete";
    else run("delete", {name:previous}, display);
  };
  return site => {
    if (url !== site) {
      reset();
      dialog.close();
      url = site;
    }
  };
}
