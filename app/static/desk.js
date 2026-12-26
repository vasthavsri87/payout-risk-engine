"use strict";
const $ = (id) => document.getElementById(id);
const money = (cents) =>
  (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
const clock = (t) =>
  new Date(t * 1000).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
const escapeText = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
const labels = {
  review: "In review",
  paid: "Paid",
  dispute: "Disputed",
  rejected: "Rejected",
  refunded: "Refunded",
};
const tag = (status) =>
  '<span class="tag ' + status + '">' + labels[status] + "</span>";
const short = (p) => "PO-" + p.id.slice(0, 7).toUpperCase();
const account = (p) => state.accounts.find((a) => a.id === p.account);
let state,
  selected,
  filter = "all",
  timer;
function notify(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), 4000);
}
async function api(path, body, headers = {}) {
  const response = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", ...headers },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  const payload = await response.json();
  if (!response.ok)
    throw Error(
      typeof payload.detail === "string"
        ? payload.detail
        : "Check the entered values.",
    );
  return payload;
}
function person(a, caption) {
  return (
    '<div class="person"><span class="avatar">' +
    a.name
      .split(" ")
      .map((n) => n[0])
      .join("") +
    "</span><div><b>" +
    escapeText(a.name) +
    "</b><small>" +
    caption +
    "</small></div></div>"
  );
}
function meter(score) {
  const color = score >= 55 ? "#cc5555" : score >= 25 ? "#e3a33c" : "#179677";
  return (
    '<div class="meter"><div class="track"><i style="width:' +
    score +
    "%;background:" +
    color +
    '"></i></div>' +
    score.toFixed(1) +
    "</div>"
  );
}
async function load() {
  try {
    state = await api("state");
    $("mode").textContent = "Simulation · " + state.mode;
    const sum = (key) => state.accounts.reduce((n, a) => n + a[key], 0);
    const count = (status) =>
      state.payouts.filter((p) => p.status === status).length;
    const disputed = state.payouts
      .filter((p) => p.status === "dispute")
      .reduce((n, p) => n + p.cents, 0);
    $("metrics").innerHTML = [
      ["Net paid", money(sum("paid")), "Includes open disputes"],
      [
        "Funds on hold",
        money(sum("held")),
        count("review") + " awaiting approval",
      ],
      ["Open disputes", count("dispute"), money(disputed) + " contested"],
      [
        "Transactions",
        state.payouts.length,
        count("rejected") + " rejected · " + count("refunded") + " refunded",
      ],
    ]
      .map(
        ([k, v, n]) =>
          '<div class="metric"><label>' +
          k +
          "</label><b>" +
          v +
          "</b><small>" +
          n +
          "</small></div>",
      )
      .join("");
    $("balances").innerHTML =
      "<table><thead><tr><th>Account</th><th>Age</th><th>Identity</th><th>Available</th><th>Held</th><th>Net paid</th></tr></thead><tbody>" +
      state.accounts
        .map(
          (a) =>
            "<tr><td>" +
            person(a, a.id) +
            "</td><td>" +
            a.age +
            " days</td><td>" +
            (a.verified ? "Verified" : "Unverified") +
            "</td><td>" +
            money(a.available) +
            "</td><td>" +
            money(a.held) +
            "</td><td>" +
            money(a.paid) +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table>";
    render();
  } catch (e) {
    notify(e.message);
  }
}
function render() {
  if (!state) return;
  const groups = {
    all: "All",
    review: "In review",
    dispute: "Disputes",
    paid: "Paid",
    closed: "Rejected & refunded",
  };
  $("filters").innerHTML = Object.entries(groups)
    .map(
      ([key, name]) =>
        '<button data-filter="' +
        key +
        '" class="' +
        (key === filter ? "active" : "") +
        '">' +
        name +
        "</button>",
    )
    .join("");
  const q = $("search").value.trim().toLowerCase();
  const items = state.payouts.filter(
    (p) =>
      (filter === "all" ||
        filter === p.status ||
        (filter === "closed" && ["rejected", "refunded"].includes(p.status))) &&
      [p.id, p.account, short(p), account(p).name]
        .join(" ")
        .toLowerCase()
        .includes(q),
  );
  const p = items.find((i) => i.id === selected) || items[0];
  selected = p?.id;
  $("rows").innerHTML = items
    .map(
      (i) =>
        '<tr tabindex="0" data-id="' +
        i.id +
        '" class="' +
        (i.id === selected ? "selected" : "") +
        '"><td>' +
        person(account(i), short(i)) +
        "</td><td><b>" +
        money(i.cents) +
        "</b></td><td>" +
        meter(i.risk.score) +
        "</td><td>" +
        tag(i.status) +
        '</td><td class="muted" title="' +
        new Date(i.created * 1000).toLocaleString() +
        '">' +
        clock(i.created) +
        "</td></tr>",
    )
    .join("");
  $("footer").textContent =
    items.length + " of " + state.payouts.length + " payouts · Local time";
  if (!p) {
    $("details").innerHTML =
      '<div class="block">No matching transactions.</div>';
    return;
  }
  const actions =
    p.status === "review"
      ? { reject: "Reject", approve: "Approve" }
      : p.status === "dispute"
        ? { dismiss: "Dismiss", refund: "Refund" }
        : p.status === "paid" && !p.reason
          ? { claim: "Open dispute" }
          : {};
  const facts = Object.entries(p.evidence)
    .map(
      ([k, v]) =>
        "<p><b>" +
        k[0].toUpperCase() +
        k.slice(1) +
        "</b> · " +
        escapeText(v) +
        "</p>",
    )
    .join("");
  $("details").innerHTML =
    '<div class="panel-title"><h2>Payout details</h2>' +
    tag(p.status) +
    "</div>" +
    '<div class="block"><small>' +
    short(p) +
    " · " +
    p.account +
    '</small><div class="amount">' +
    money(p.cents) +
    "</div>" +
    escapeText(account(p).name) +
    " · " +
    p.destination +
    " destination" +
    (p.reason ? "<p>Claim · " + p.reason + "</p>" : "") +
    '<div class="actions">' +
    Object.entries(actions)
      .map(
        ([k, v]) =>
          '<button data-action="' +
          k +
          '" class="' +
          (["reject", "dismiss"].includes(k) ? "reject" : "primary") +
          '">' +
          v +
          "</button>",
      )
      .join("") +
    "</div></div>" +
    '<div class="block"><div class="split"><b>XGBoost risk score</b>' +
    meter(p.risk.score) +
    "</div>" +
    (p.risk.signals
      .map((s) => '<p class="signal">' + escapeText(s) + "</p>")
      .join("") || '<p class="muted">No escalation rule triggered.</p>') +
    "</div>" +
    (facts
      ? '<div class="block"><h3>Investigation evidence</h3>' + facts + "</div>"
      : "") +
    '<div class="block"><h3>Ledger history</h3><div class="timeline">' +
    state.events
      .filter((e) => e.payout === p.id)
      .map(
        (e) =>
          "<p><b>" +
          e.kind.toUpperCase() +
          "</b> · " +
          clock(e.at) +
          "<br>" +
          escapeText(e.note) +
          "<br><small>Available " +
          money(e.available_delta) +
          " · Held " +
          money(e.held_delta) +
          "</small></p>",
      )
      .join("") +
    "</div></div>";
}
function view(wallets) {
  $("balances").hidden = !wallets;
  document.querySelector(".layout").hidden = wallets;
  $("wallets").classList.toggle("active", wallets);
  $("payouts").classList.toggle("active", !wallets);
  $("title").textContent = wallets ? "Account balances" : "Payout overview";
}
function modal(action) {
  if (!state) return;
  const pid = selected,
    key = crypto.randomUUID();
  const titles = {
    create: "New payout",
    approve: "Approve payout",
    reject: "Reject and release funds",
    refund: "Refund payout",
    dismiss: "Dismiss dispute",
    claim: "Open dispute",
  };
  $("error").textContent = "";
  $("submit").textContent = $("modalTitle").textContent = titles[action];
  $("fields").innerHTML =
    action === "create"
      ? '<label for="account">Trader · available balance</label><select id="account">' +
        state.accounts
          .map(
            (a) =>
              '<option value="' +
              a.id +
              '">' +
              escapeText(a.name) +
              " · " +
              money(a.available) +
              (a.verified ? "" : " (unverified)") +
              "</option>",
          )
          .join("") +
        '</select><label for="amount">Amount in USD</label><input type="number" step=".01" min=".01" max="25000" required id="amount" placeholder="0.00"><label for="dest">Destination</label><select id="dest"><option value="saved">Saved bank account</option><option value="new">New bank account</option></select><label><input type="checkbox" id="device"> Device changed</label><small>Simulated transfers only. $5,000 or more requires review.</small>'
      : action === "claim"
        ? '<label for="reason">Claim type</label><select id="reason"><option value="missing">Payment missing</option><option value="unauthorized">Unauthorized payout</option><option value="duplicate">Duplicate payment</option></select>'
        : '<label for="note">Decision note</label><textarea id="note" required minlength="4" maxlength="180" rows="3"></textarea><label for="token">Reviewer token</label><input type="password" required id="token" autocomplete="off">' +
          (state.demo_token
            ? "<small>Local demo token is <b>demo-review</b></small>"
            : "");
  $("form").onsubmit = async (event) => {
    event.preventDefault();
    $("submit").disabled = true;
    try {
      const path = "payouts/" + pid;
      const p =
        action === "create"
          ? await api(
              "payouts",
              {
                account: $("account").value,
                cents: Math.round(Number($("amount").value) * 100),
                destination: $("dest").value,
                device: $("device").checked,
              },
              { "Idempotency-Key": key },
            )
          : action === "claim"
            ? await api(path + "/disputes", { reason: $("reason").value })
            : await api(
                path + "/decision",
                { action, note: $("note").value },
                { "X-Reviewer-Token": $("token").value },
              );
      $("modal").close();
      selected = p.id;
      filter = "all";
      $("search").value = "";
      view(false);
      await load();
      notify(short(p) + " · " + labels[p.status]);
    } catch (e) {
      $("error").textContent = e.message;
    } finally {
      $("submit").disabled = false;
    }
  };
  $("modal").showModal();
}
$("search").oninput = render;
$("filters").onclick = (e) => {
  if (e.target.dataset.filter) {
    filter = e.target.dataset.filter;
    render();
  }
};
$("rows").onclick = (e) => {
  const row = e.target.closest("tr");
  if (row) {
    selected = row.dataset.id;
    render();
    if (innerWidth <= 965) $("details").scrollIntoView({ behavior: "smooth" });
  }
};
$("rows").onkeydown = (e) => {
  if (e.key === "Enter") e.target.click();
};
$("details").onclick = (e) => {
  if (e.target.dataset.action) modal(e.target.dataset.action);
};
$("refresh").onclick = load;
$("new").onclick = () => modal("create");
$("close").onclick = () => $("modal").close();
$("payouts").onclick = () => view(false);
$("wallets").onclick = () => view(true);
load();
