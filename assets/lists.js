// The Markdown is the one list. Filter the rows in place so links, attribution,
// source order and the full no-script view stay the same after each refresh.
(() => {
  const logoIndex = new URL("logos.json", document.currentScript.src);
  const ownSite = "https://nursingjobs.now";
  const logos = new Map();
  const lists = [];
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  // The comparison may have fifty full state cards. Let a nurse go straight
  // to a state without losing the comparison or maintaining another index.
  const statesLink = document.querySelector('nav a[href="#by-state"]');
  if (statesLink) {
    const heading = document.getElementById("by-state");
    const states = new Map();
    for (let part = heading?.nextElementSibling; part && part.tagName !== "H2"; part = part.nextElementSibling) {
      for (const link of part.querySelectorAll('a[href*="/states/"], tbody td:first-child a[href]')) {
        states.set(link.href, link.textContent.trim());
      }
    }
    if (states.size > 1) {
      const menu = element("details", "", "states");
      const trigger = element("summary", statesLink.textContent);
      const choices = element("div", "", "choices");
      statesLink.replaceWith(menu);
      statesLink.textContent = "All states on this list";
      choices.append(statesLink);
      const options = [...states].sort((a, b) => a[1].localeCompare(b[1]));
      for (const [url, name] of options) {
        const link = element("a", name);
        link.href = url;
        choices.append(link);
      }
      menu.append(trigger, choices);
      menu.addEventListener("keydown", event => {
        if (event.key === "Escape") {
          menu.open = false;
          trigger.focus();
        }
      });
      statesLink.addEventListener("click", () => { menu.open = false; });
    }
  }

  for (const table of document.querySelectorAll("main table")) {
    if (!table.tHead || !table.tBodies.length) continue;
    const columns = Array.from(table.tHead.rows[0].cells, cell => cell.textContent.trim());
    const job = columns.findIndex(label => ["Job", "Program or job", "Event"].includes(label));
    if (job < 0) continue;
    const employer = columns.findIndex(label => ["Employer", "Agency"].includes(label));
    const place = columns.findIndex(label => ["Where", "Where, in the posting"].includes(label));
    const rows = Array.from(table.tBodies[0].rows, row => {
      const company = row.cells[employer];
      const name = company?.textContent.trim();
      const locationCell = row.cells[place];
      const places = locationCell?.textContent.split(";").map(s => s.trim()).filter(Boolean) || [];
      let locations;
      if (places.length > 1 && !locationCell.querySelector("a")) {
        locations = element("details", "", "places");
        locations.append(element("summary", places[0] + " +" + (places.length - 1)), element("div", places.join("; ")));
        locationCell.replaceChildren(locations);
      }
      if (name) {
        const mark = element("span", name.slice(0, 1).toUpperCase(), "logo");
        mark.setAttribute("aria-hidden", "true");
        company.classList.add("employer");
        company.prepend(mark);
        const link = row.cells[job]?.querySelector("a[href]");
        if (link?.origin === ownSite) {
          const [, section, slug] = link.pathname.split("/");
          if (section === "jobs" && slug) logos.set(mark, slug);
        }
      }
      return {row, employer: name ? [name] : [], place: places, locations};
    });
    lists.push({table, rows, companyLabel: columns[employer]});
  }

  if (logos.size) {
    fetch(logoIndex).then(res => res.ok ? res.json() : []).then(names => {
      const available = new Set(names);
      for (const [mark, slug] of logos) {
        if (!available.has(slug)) continue;
        const image = new Image(28, 28);
        image.alt = "";
        image.loading = "lazy";
        image.decoding = "async";
        image.onerror = () => image.remove();
        image.onload = () => image.classList.add("loaded");
        image.src = ownSite + "/platform-logos/" + encodeURIComponent(slug) + ".png";
        mark.append(image);
      }
    }).catch(() => {}); // The employer's initial is already visible offline.
  }

  // Grouped pages have their own state, specialty or date navigation.
  if (lists.length !== 1) return;
  const {table, rows, companyLabel} = lists[0];
  const bar = element("div", "", "filters");
  const controls = [];
  const reset = element("button", "Clear filters");
  const count = element("output");
  count.setAttribute("aria-live", "polite");
  for (const [key, label] of [["employer", companyLabel], ["place", "Location"]]) {
    const options = [...new Set(rows.flatMap(r => r[key]))].sort((a, b) => a.localeCompare(b));
    if (options.length < 2) continue;
    const menu = element("details");
    const trigger = element("summary", label);
    const choices = element("div", "", "choices");
    const buttons = new Map();
    for (const value of ["", ...options]) {
      const button = element("button", value || "All");
      button.addEventListener("click", () => select(key, value));
      buttons.set(value, button);
      choices.append(button);
    }
    menu.append(trigger, choices);
    menu.addEventListener("toggle", () => {
      if (menu.open) for (const other of controls) if (other.menu !== menu) other.menu.open = false;
    });
    menu.addEventListener("keydown", event => {
      if (event.key === "Escape") {
        menu.open = false;
        trigger.focus();
      }
    });
    controls.push({key, label, buttons, trigger, menu});
    bar.append(menu);
  }
  if (!controls.length) return;
  bar.id = table.id;
  table.removeAttribute("id");
  reset.addEventListener("click", () => select());
  bar.append(reset, count);
  table.before(bar);

  function render() {
    const params = new URLSearchParams(location.search);
    const chosen = [];
    for (const {key, label, menu, buttons, trigger} of controls) {
      const value = buttons.has(params.get(key)) ? params.get(key) : "";
      if (value) chosen.push({key, value});
      trigger.textContent = value || label;
      trigger.setAttribute("aria-label", value ? label + ", " + value : label);
      menu.open = false;
      for (const [option, button] of buttons) button.setAttribute("aria-pressed", String(value === option));
    }
    let shown = 0;
    for (const r of rows) {
      r.row.hidden = !chosen.every(({key, value}) => r[key].includes(value));
      if (r.row.hidden) continue;
      shown++;
      if (r.locations) {
        const town = params.get("place");
        const first = r.place.includes(town) ? town : r.place[0];
        r.locations.querySelector("summary").textContent = first + " +" + (r.place.length - 1);
      }
    }
    count.textContent = shown ? "Showing " + shown + " of " + rows.length : "No matches. Clear a filter to see more.";
    reset.hidden = !chosen.length;
  }

  function select(key, value) {
    const url = new URL(location.href);
    if (value) url.searchParams.set(key, value);
    else if (key) url.searchParams.delete(key);
    else for (const control of controls) url.searchParams.delete(control.key);
    url.hash = bar.id;
    history.pushState(null, "", url);
    render();
    (controls.find(control => control.key === key) || controls[0]).trigger.focus({preventScroll: true});
    bar.scrollIntoView({block: "start"});
  }

  addEventListener("popstate", render);
  render();
})();
