/* Hospital workflow screens: OPD token queue, IPD billing (deposits, interim bill, cashless pre-auth,
   packages, MLC), lab & radiology, pharmacy batches / expiry / Schedule H1 register.
   Extends the globals defined in dashboard.html: T, TABS, views, api, table, h, t, aed, printDoc, printBtn, me. */
(function () {
  Object.assign(T.en, {queue: "OPD Queue", ipd: "IPD Billing", lab: "Lab", stock: "Batches & Register",
    issueToken: "Issue token", callNext: "Call next", display: "Open waiting-room display", priority: "Priority",
    department: "Department", admitted: "Admitted", interim: "Interim bill", deposits: "Advance deposits", addDeposit: "Add deposit",
    refund: "Refund", postCharge: "Post charge", preauth: "Cashless pre-authorisation", request: "Request", decide: "Record insurer reply",
    pkg: "Package", setPkg: "Set package", mlc: "Mark as medico-legal case (MLC)", orders: "Orders", newOrder: "New order",
    collect: "Collect sample", results: "Enter results", verify: "Verify", receive: "Receive batch", expiry: "Expiry report",
    h1: "Schedule H1 / X register", amount: "Amount", method: "Method", reference: "Reference (UTR / txn no.)", qty: "Qty"});
  T.hi = Object.assign(T.hi || {}, {queue: "ओपीडी कतार", ipd: "आईपीडी बिलिंग", lab: "लैब", stock: "बैच और रजिस्टर",
    issueToken: "टोकन दें", callNext: "अगला बुलाएं", display: "वेटिंग-रूम स्क्रीन खोलें", priority: "प्राथमिकता", department: "विभाग",
    interim: "अंतरिम बिल", deposits: "एडवांस जमा", addDeposit: "जमा जोड़ें", refund: "रिफंड", postCharge: "चार्ज जोड़ें",
    preauth: "कैशलेस प्री-ऑथ", request: "अनुरोध", decide: "बीमा का जवाब दर्ज करें", pkg: "पैकेज", setPkg: "पैकेज लगाएं",
    mlc: "एमएलसी (मेडिको-लीगल) चिह्नित करें", orders: "ऑर्डर", newOrder: "नया ऑर्डर", collect: "सैंपल लें", results: "रिज़ल्ट डालें",
    verify: "सत्यापित करें", receive: "बैच प्राप्त करें", expiry: "एक्सपायरी रिपोर्ट", h1: "शेड्यूल H1 / X रजिस्टर",
    amount: "राशि", method: "तरीका", reference: "संदर्भ (UTR)", qty: "मात्रा"});
  T.mr = Object.assign(T.mr || {}, {console: "रुग्णालय कन्सोल", openChat: "AI रिसेप्शनिस्ट", logout: "लॉग आउट", signIn: "साइन इन",
    overview: "सारांश", patients: "रुग्ण", appointments: "अपॉइंटमेंट", beds: "बेड", pharmacy: "फार्मसी", billing: "बिलिंग",
    apptsToday: "आजच्या अपॉइंटमेंट", patientsN: "रुग्ण", admitted: "दाखल", revenue: "आजचे उत्पन्न", outstanding: "थकबाकी",
    search: "शोधा", register: "रुग्ण नोंदणी", first: "नाव", last: "आडनाव", phone: "मोबाइल", dob: "जन्मतारीख", gender: "लिंग",
    symptoms: "लक्षणे / कारण", findSlots: "AI: योग्य वेळ शोधा", book: "बुक करा", invoices: "बिले", none: "काहीही नाही",
    account: "खाते", queue: "ओपीडी रांग", ipd: "आयपीडी बिलिंग", lab: "लॅब", stock: "बॅच व रजिस्टर", issueToken: "टोकन द्या",
    callNext: "पुढील बोलवा", display: "प्रतीक्षा-कक्ष स्क्रीन उघडा", priority: "प्राधान्य", department: "विभाग",
    interim: "अंतरिम बिल", deposits: "अनामत रक्कम", addDeposit: "रक्कम जमा करा", refund: "परतावा", postCharge: "शुल्क जोडा",
    preauth: "कॅशलेस पूर्व-मंजुरी", pkg: "पॅकेज", mlc: "एमएलसी (मेडिको-लीगल) म्हणून नोंदवा", orders: "ऑर्डर",
    collect: "नमुना घ्या", results: "निकाल भरा", verify: "पडताळा", amount: "रक्कम", method: "पद्धत", qty: "संख्या"});

  // tab order: insert the new screens before "account"
  const acc = TABS.account; delete TABS.account;
  TABS.queue = ["admin", "doctor", "nurse", "receptionist"];
  TABS.ipd = ["admin", "billing", "receptionist", "doctor", "nurse"];
  TABS.lab = ["admin", "lab", "doctor", "nurse"];
  if (MARKET.code === "IN") TABS.stock = ["admin", "pharmacist"];
  TABS.account = acc;

  const $ = id => document.getElementById(id);
  const msg = (id, text, ok) => { const el = $(id); if (el) el.innerHTML = `<p class="${ok ? "pill ok" : "error"}">${h(text)}</p>`; };
  const post = (url, body) => api(url, {method: "POST", body: JSON.stringify(body || {})});
  const can = (...roles) => me.role === "admin" || roles.includes(me.role);
  const form = el => { const d = Object.fromEntries(new FormData(el)); Object.keys(d).forEach(k => d[k] === "" && delete d[k]); return d; };
  const METHODS = MARKET.code === "IN" ? ["upi", "cash", "card", "net_banking", "cheque"] : ["card", "cash", "bank_transfer", "apple_pay"];
  let deptCache = null;
  async function departments() {
    if (!deptCache) deptCache = await api("/api/departments").catch(() => []);
    return deptCache;
  }

  // ---------------------------------------------------------------- OPD queue
  views.queue = async function (v) {
    const depts = await departments();
    const sel = localStorage.getItem("hms_dept") || (depts.find(d => d.code === "IM") || depts[0] || {}).id;
    v.innerHTML = `<div class="card"><div class="row">
        <div><label>${t("department")}</label><select id="qdept">${depts.map(d => `<option value="${d.id}" ${String(d.id) === String(sel) ? "selected" : ""}>${h(d.name_en)}</option>`).join("")}</select></div>
        <button id="qnext">${t("callNext")}</button>
        <a class="btn secondary" target="_blank" id="qdisp" href="/queue">${t("display")}</a></div>
      <form id="qform" class="row section"><div style="flex:2">${patientPicker("qPt", t("pickPatient") + " (optional: walk-in)")}</div>
        <div><label>${t("priority")}</label><select name="priority"><option value="">auto (60+ = senior)</option>
          ${["normal", "senior", "pregnant", "disabled", "emergency"].map(p => `<option>${p}</option>`).join("")}</select></div>
        <button>${t("issueToken")}</button></form><div id="qmsg"></div></div>
      <div class="card section" id="qlist"></div>`;
    const dept = () => $("qdept").value;
    const load = async () => {
      localStorage.setItem("hms_dept", dept());
      const code = (depts.find(d => String(d.id) === dept()) || {}).code || "";
      $("qdisp").href = "/queue?department=" + encodeURIComponent(code);
      const rows = await api(`/api/opd/queue?department_id=${dept()}`);
      $("qlist").innerHTML = table(rows, [["Token", r => `<b>${h(r.label)}</b>`], ["Patient", r => h(r.patient_name || "walk-in")],
        [t("priority"), r => r.priority === "normal" ? "" : `<span class="pill warn">${h(r.priority)}</span>`],
        ["Status", r => `<span class="pill ${r.status === "called" || r.status === "in_consult" ? "ok" : ""}">${h(r.status)}</span>`],
        ["Wait", r => r.status === "waiting" ? `${r.ahead} ahead · ~${r.wait_minutes} min` : ""], ["Room", "room"],
        ["", r => ({waiting: ["called", "skipped"], called: ["in_consult", "waiting", "skipped"], in_consult: ["done"], skipped: ["waiting"]}[r.status] || [])
          .map(s => `<button class="secondary" data-tok="${r.id}" data-st="${s}">${s.replace("_", " ")}</button>`).join(" ") + " " + printBtn("token", r.id)]]);
      $("qlist").querySelectorAll("button[data-tok]").forEach(b => b.onclick = async () => {
        try { await post(`/api/opd/tokens/${b.dataset.tok}/status`, {status: b.dataset.st}); load(); } catch (e) { msg("qmsg", e.message); } });
    };
    $("qdept").onchange = load;
    $("qnext").onclick = async () => { try { const r = await post("/api/opd/call-next", {department_id: +dept(), doctor_id: me.staff_id || undefined});
      msg("qmsg", r.token ? `${r.token.label} → ${r.token.room || ""}` : r.message, true); load(); } catch (e) { msg("qmsg", e.message); } };
    const qPicker = bindPicker("qPt");
    $("qform").onsubmit = async e => { e.preventDefault();
      const d = form(e.target); d.department_id = +dept(); if (qPicker.id()) d.patient_id = qPicker.id();
      await busy(e.target.querySelector("button:not([type])") || e.target.querySelector("button"), async () => {
        try { const tok = await post("/api/opd/tokens", d); msg("qmsg", `${tok.label} · ~${tok.wait_minutes} min`, true);
          $("qPt").value = ""; $("qPt_sel").innerHTML = ""; window.ctxPatient = null; e.target.reset(); load();
          if (confirm(`Print token ${tok.label}?`)) printDoc("token", tok.id); }
        catch (err) { msg("qmsg", err.message); } }); };
    await load();
  };

  // ---------------------------------------------------------------- IPD billing
  views.ipd = async function (v) {
    const adms = await api("/api/admissions");
    v.innerHTML = `<div class="card"><h3>${t("admitted")}</h3>${table(adms, [["IP No.", r => "ADM-" + r.id], ["Patient", "patient_name"], ["MRN", "mrn"],
      ["Ward", r => h(r.ward_name + " · " + r.bed_no)], ["Payer", r => `<span class="pill">${h(r.payer || "self")}</span>`],
      ["", r => (r.is_mlc ? '<span class="pill bad">MLC</span> ' : "") + `<button data-adm="${r.id}">${t("interim")}</button>`]])}</div>
      <div id="ipdBox" class="section"></div>`;
    v.querySelectorAll("button[data-adm]").forEach(b => b.onclick = () => openAdmission(+b.dataset.adm));
    if (adms.length) openAdmission(adms[0].id);
  };

  async function openAdmission(aid) {
    const box = $("ipdBox");
    const [ib, pkgs] = await Promise.all([api(`/api/admissions/${aid}/interim-bill`), api("/api/packages").catch(() => [])]);
    const alerts = ib.alerts.map(a => `<p class="pill ${a.level === "warning" ? "bad" : "warn"}">⚠ ${h(a.message)}</p>`).join(" ");
    box.innerHTML = `<div class="grid">
      <div class="card"><h3>${t("interim")} · ADM-${aid}</h3><div class="kpi">${aed(ib.total)}</div>
        <p class="muted">${ib.bed_days} day(s) · ${h(ib.payer || "self")}${ib.insurer ? " · " + h(ib.insurer.name) : ""}${ib.package ? " · " + h(ib.package.name) : ""}</p>${alerts}</div>
      <div class="card"><h3>${ib.approved_amount != null ? "Approved / insurer est." : "Insurer estimate"}</h3><div class="kpi">${ib.approved_amount != null ? aed(ib.approved_amount) : "—"}</div>
        <p class="muted">Insurer ${aed(ib.insurer_estimate)} · Patient ${aed(ib.patient_estimate)}</p></div>
      <div class="card"><h3>${t("deposits")}</h3><div class="kpi">${aed(ib.deposits.available)}</div>
        <p class="muted">${ib.balance >= 0 ? "To collect " + aed(ib.balance) : "Refundable " + aed(-ib.balance)}</p></div></div>
      <div class="card section"><div class="row"><h3 style="flex:1">${t("interim")}</h3>${printBtn("interim", aid, "🖨 " + t("interim"))} ${printBtn("discharge", aid, "🖨 Discharge summary")}</div>
        ${table(ib.lines, [["Item", "description"], ["HSN/SAC", "hsn_sac"], ["Batch", "batch_no"], [t("qty"), "quantity"], ["Rate", r => aed(r.unit_price)],
          [MARKET.tax_name, r => Math.round(r.vat_rate * 100) + "%"], ["Amount", r => aed(r.line_total * (1 + r.vat_rate))]])}
        ${ib.notes.map(n => `<p class="muted">${h(n)}</p>`).join("")}</div>
      <div class="grid section">
        ${can("billing", "receptionist") ? `<form class="card" id="depForm"><h3>${t("addDeposit")}</h3>
          <label>${t("amount")}</label><input name="amount" type="number" step="0.01" required>
          <label>${t("method")}</label><select name="method">${METHODS.map(m => `<option>${m}</option>`).join("")}</select>
          <label>${t("reference")}</label><input name="reference">
          <label><input type="checkbox" name="kind" value="refund" style="width:auto"> ${t("refund")}</label>
          <button class="section">${t("addDeposit")}</button>${ib.upi_link ? `<p class="muted">UPI: <a href="${h(ib.upi_link)}">${h(ib.upi_link.slice(0, 48))}…</a></p>` : ""}<div id="depMsg"></div></form>` : ""}
        ${can("doctor", "nurse", "billing") ? `<form class="card" id="chgForm"><h3>${t("postCharge")}</h3>
          <label>Service code</label><input name="service_code" placeholder="IP-VISIT, NURSING, OXYGEN…">
          <label>or medicine ID</label><input name="medicine_id" type="number">
          <label>${t("qty")}</label><input name="quantity" type="number" value="1" step="0.5">
          <button class="section">${t("postCharge")}</button><div id="chgMsg"></div></form>` : ""}
        ${ib.insurer ? `<div class="card"><h3>${t("preauth")}</h3>${table(ib.preauths, [["Stage", "stage"], ["Asked", r => aed(r.requested_amount)],
            ["Approved", r => r.approved_amount == null ? "" : aed(r.approved_amount)], ["Status", r => `<span class="pill">${h(r.status)}</span>`],
            ["", r => can("billing") && ["pending", "query"].includes(r.status) ? `<button class="secondary" data-pa="${r.id}">${t("decide")}</button>` : ""]])}
          ${can("billing", "doctor") ? `<form id="paForm" class="row section"><select name="stage"><option>initial</option><option>enhancement</option><option>final</option></select>
            <input name="requested_amount" type="number" placeholder="${t("amount")}" value="${Math.ceil(ib.total)}"><button>${t("request")}</button></form>` : ""}<div id="paMsg"></div></div>` : ""}
        <div class="card"><h3>${t("pkg")} / MLC</h3>
          ${can("billing", "receptionist", "doctor") ? `<div class="row"><select id="pkgSel"><option value="">—</option>${pkgs.map(p => `<option value="${p.id}" ${ib.package && ib.package.id === p.id ? "selected" : ""}>${h(p.code)} · ${h(p.name)} · ${aed(p.price)}</option>`).join("")}</select>
            <button class="secondary" id="pkgBtn">${t("setPkg")}</button></div>` : ""}
          ${can("doctor", "nurse") ? `<div class="row section"><input id="mlcPs" placeholder="Police station"><button class="secondary" id="mlcBtn">${t("mlc")}</button></div>` : ""}<div id="pkMsg"></div></div>
      </div>`;
    const reopen = () => openAdmission(aid);
    const df = $("depForm");
    if (df) df.onsubmit = async e => { e.preventDefault(); const d = form(e.target); d.kind = d.kind || "deposit";
      try { await post(`/api/admissions/${aid}/deposits`, d); reopen(); } catch (err) { msg("depMsg", err.message); } };
    const cf = $("chgForm");
    if (cf) cf.onsubmit = async e => { e.preventDefault(); const d = form(e.target); if (d.medicine_id) d.medicine_id = +d.medicine_id;
      try { await post(`/api/admissions/${aid}/charges`, d); reopen(); } catch (err) { msg("chgMsg", err.message); } };
    const pf = $("paForm");
    if (pf) pf.onsubmit = async e => { e.preventDefault();
      try { await post(`/api/admissions/${aid}/preauths`, form(e.target)); reopen(); } catch (err) { msg("paMsg", err.message); } };
    box.querySelectorAll("button[data-pa]").forEach(b => b.onclick = async () => {
      const amt = prompt("Approved amount (leave empty to reject)");
      if (amt === null) return;
      const ref = amt ? prompt("Insurer / TPA reference") : null;
      try { await post(`/api/preauths/${b.dataset.pa}/decision`, amt ? {status: "approved", approved_amount: +amt, reference: ref} : {status: "rejected"}); reopen(); }
      catch (err) { msg("paMsg", err.message); } });
    const pb = $("pkgBtn");
    if (pb) pb.onclick = async () => { try { await post(`/api/admissions/${aid}/package`, {package_id: +$("pkgSel").value || null}); reopen(); } catch (e) { msg("pkMsg", e.message); } };
    const mb = $("mlcBtn");
    if (mb) mb.onclick = async () => { try { const a = await post(`/api/admissions/${aid}/mlc`, {police_station: $("mlcPs").value || undefined});
      msg("pkMsg", "MLC " + a.mlc_number, true); } catch (e) { msg("pkMsg", e.message); } };
  }

  // ---------------------------------------------------------------- lab
  views.lab = async function (v) {
    const status = localStorage.getItem("hms_lab_status") || "";
    const [orders, tests] = await Promise.all([api("/api/lab/orders" + (status ? "?status=" + status : "")), api("/api/lab/tests")]);
    v.innerHTML = `${can("doctor") ? `<form class="card" id="loForm"><h3>${t("newOrder")}</h3><div class="row">
        <div style="flex:2">${patientPicker("loPt")}</div>
        <div><label>${t("priority")}</label><select name="priority"><option>routine</option><option>urgent</option><option>stat</option></select></div></div>
        <div class="section">${tests.map(x => `<label style="display:inline-block;margin:2px 10px 2px 0"><input type="checkbox" name="t" value="${h(x.code)}" style="width:auto"> ${h(x.name)} <span class="muted">${aed(x.price)}</span></label>`).join("")}</div>
        <button class="section">${t("newOrder")}</button><div id="loMsg"></div></form>` : ""}
      <div class="card section"><div class="row"><h3 style="flex:1">${t("orders")}</h3>
        <select id="loStatus">${["", "ordered", "collected", "resulted", "verified"].map(s => `<option value="${s}" ${s === status ? "selected" : ""}>${s || "all"}</option>`).join("")}</select></div>
        ${table(orders, [["No.", "order_no"], ["Patient", "patient_name"], [t("priority"), r => `<span class="pill ${r.priority === "routine" ? "" : "bad"}">${h(r.priority)}</span>`],
          ["Status", r => `<span class="pill">${h(r.status)}</span>`], ["Sample", "sample_id"], ["", r => `<button class="secondary" data-lo="${r.id}">Open</button>`]])}</div>
      <div id="loBox" class="section"></div>`;
    $("loStatus").onchange = e => { localStorage.setItem("hms_lab_status", e.target.value); reload(); };
    const lf = $("loForm");
    const loPicker = lf ? bindPicker("loPt") : null;
    if (lf) lf.onsubmit = async e => { e.preventDefault(); const fd = new FormData(e.target);
      if (!loPicker.id()) return msg("loMsg", t("choosePatient"));
      if (!fd.getAll("t").length) return msg("loMsg", "Tick at least one test");
      try { const o = await post("/api/lab/orders", {patient_id: loPicker.id(), priority: fd.get("priority"), test_codes: fd.getAll("t")});
        window.ctxCarry = false; await reload(o.order_no + " ✓" + (o.admission_id ? " · added to the in-patient bill" : " · bill raised for the patient")); } catch (err) { msg("loMsg", err.message); } };
    v.querySelectorAll("button[data-lo]").forEach(b => b.onclick = () => openOrder(+b.dataset.lo, v));
  };

  async function openOrder(oid, v) {
    const o = await api(`/api/lab/orders/${oid}`);
    const box = $("loBox");
    const editable = can("lab") && ["collected", "resulted"].includes(o.status);
    box.innerHTML = `<div class="card"><div class="row"><h3 style="flex:1">${h(o.order_no)} · ${h(o.patient_name)} · ${h(o.status)}</h3>
        ${o.status === "ordered" && can("nurse", "lab") ? `<button id="loCollect">${t("collect")}</button>` : ""}
        ${o.status === "resulted" && can("lab", "doctor") ? `<button id="loVerify">${t("verify")}</button>` : ""}
        ${o.status === "verified" ? printBtn("lab", oid, "🖨 Report") : ""}</div>
      ${o.critical.length ? `<p class="pill bad">CRITICAL: ${h(o.critical.join(", "))} — inform the doctor now</p>` : ""}
      <form id="resForm">${table(o.items, [["Test", "name"], ["Result", r => editable
          ? (r.category === "radiology" || r.ref_low == null && r.ref_high == null
            ? `<textarea name="text_${r.test_id}" rows="1">${h(r.result_text || "")}</textarea>`
            : `<input name="value_${r.test_id}" type="number" step="any" value="${r.result_value ?? ""}">`)
          : h(r.result_value ?? r.result_text ?? "")], ["Unit", "unit"], ["Ref.", "ref_text"],
        ["Flag", r => r.flag ? `<span class="pill ${["HH", "LL"].includes(r.flag) ? "bad" : "warn"}">${h(r.flag)}</span>` : ""]])}
        ${editable ? `<button class="section">${t("results")}</button>` : ""}</form><div id="resMsg"></div></div>`;
    const c = $("loCollect"); if (c) c.onclick = async () => { await post(`/api/lab/orders/${oid}/collect`); openOrder(oid, v); };
    const vb = $("loVerify"); if (vb) vb.onclick = async () => { try { await post(`/api/lab/orders/${oid}/verify`); openOrder(oid, v); } catch (e) { msg("resMsg", e.message); } };
    const rf = $("resForm");
    if (editable) rf.onsubmit = async e => { e.preventDefault();
      const results = [];
      new FormData(rf).forEach((val, key) => { if (val === "") return; const [kind, id] = key.split("_");
        results.push(kind === "value" ? {test_id: +id, value: +val} : {test_id: +id, text: val}); });
      try { const r = await post(`/api/lab/orders/${oid}/results`, {results}); if (r.alert) alert(r.alert); openOrder(oid, v); } catch (err) { msg("resMsg", err.message); } };
  }

  // ---------------------------------------------------------------- pharmacy batches, expiry, Schedule H1
  views.stock = async function (v) {
    const [meds, exp, reg] = await Promise.all([api("/api/pharmacy/medicines"), api("/api/pharmacy/expiry?days=90"), api("/api/pharmacy/schedule-register")]);
    v.innerHTML = `<form class="card" id="rbForm"><h3>${t("receive")}</h3><div class="row">
        <div style="flex:2"><label>Medicine</label><select name="mid">${meds.map(m => `<option value="${m.id}">${h(m.code)} · ${h(m.name)}</option>`).join("")}</select></div>
        <div><label>Batch no.</label><input name="batch_no" required></div><div><label>Expiry</label><input name="expiry_date" type="date" required></div>
        <div><label>MRP / unit</label><input name="mrp" type="number" step="0.01" required></div><div><label>${t("qty")}</label><input name="qty" type="number" required></div>
        <div><label>Purchase price</label><input name="purchase_price" type="number" step="0.01"></div><div><label>Supplier</label><input name="supplier"></div></div>
        <button class="section">${t("receive")}</button><div id="rbMsg"></div></form>
      <div class="card section"><h3>${t("expiry")}</h3>
        ${table(exp.expired.concat(exp.expiring), [["Medicine", r => h(r.name)], ["Batch", "batch_no"], ["Expiry", "expiry_date"],
          ["Days", r => `<span class="pill ${r.expired ? "bad" : r.days_left <= 30 ? "warn" : ""}">${r.expired ? "EXPIRED" : r.days_left}</span>`], [t("qty"), "qty"], ["Value (MRP)", r => aed(r.value_at_mrp)]])}</div>
      <div class="card section"><h3>${t("h1")}</h3>${table(reg, [["Date", "ts"], ["Sch.", "schedule"], ["Drug", "medicine_name"], ["Batch", "batch_no"],
        [t("qty"), "quantity"], ["Patient", "patient_name"], ["Address", "patient_address"], ["Prescriber", "prescriber_name"]])}</div>`;
    $("rbForm").onsubmit = async e => { e.preventDefault(); const d = form(e.target); const mid = d.mid; delete d.mid;
      try { const b = await post(`/api/pharmacy/medicines/${mid}/batches`, d); await reload(`${t("receive")} ✓ ${b.batch_no} · ${b.qty}`); }
      catch (err) { msg("rbMsg", err.message); } };
  };
})();
