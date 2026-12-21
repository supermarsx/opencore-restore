"use strict";
const query = document.querySelector("#query");
const statusLine = document.querySelector("#status");
const results = document.querySelector("#results");
const entries = [...document.querySelectorAll("main section")].map(section => ({
  id: section.id, title: section.querySelector("h2").textContent,
  text: section.textContent.toLowerCase()
}));
function search() {
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  results.replaceChildren();
  if (!words.length) { statusLine.textContent = ""; return; }
  const matches = entries.filter(entry => words.every(word => entry.text.includes(word)));
  statusLine.textContent = matches.length ? `${matches.length} matching section${matches.length === 1 ? "" : "s"}` : "No matching sections. Try a symptom or disk name.";
  for (const match of matches) {
    const item = document.createElement("li"), link = document.createElement("a");
    link.href = "#" + match.id; link.textContent = match.title;
    item.append(link); results.append(item);
  }
}
query.addEventListener("input", search);
document.querySelector("#searchbar").hidden = false;
