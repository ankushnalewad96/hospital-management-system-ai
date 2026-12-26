/* Core working screens: Patients (search, patient card, visit notes, actions), Appointments (book, check-in,
   status), Beds (admit, transfer, discharge), Pharmacy (prescribe, dispense) and Billing (new bill, payments,
   void, claim check). Uses the globals from dashboard.html: T, TABS, views, api, table, h, t, aed, printDoc,
   printBtn, me, MARKET, go, render. */
(function () {
  Object.assign(T.en, {noAccess: "Your role can't open that screen", open: "Open", pickPatient: "Patient",
    pickHint: "Type name, MRN or phone", change: "change", bookAppt: "Book appointment", newVisit: "Visit note",
    prescribe: "Prescribe", orderLab: "Order lab test", admit: "Admit", newBill: "New bill", tokenFor: "OPD token",
    complaint: "Complaint", diagnosis: "Diagnosis", notes: "Notes", save: "Save", markMlc: "Mark as MLC",
    pending: "Pending prescriptions", dispense: "Dispense", addLine: "+ Add medicine", days: "Days", food: "Food",
    pattern: "Dose (M-A-N)", instructions: "Instructions", override: "Reason to override the safety warning",
    services: "Services", pay: "Take payment", voidBill: "Void", checkIn: "Check in", complete: "Complete",
    noShowBtn: "No-show", cancel: "Cancel", transfer: "Transfer", discharge: "Discharge", ward: "Ward type",
    reason: "Reason", payer: "Payer", summary: "Discharge summary", icd: "ICD-10 codes", status: "Status",
    working: "Working…", saved: "Saved", allStatuses: "All", unpaid: "Unpaid", choosePatient: "Choose a patient first",
    language: "Preferred language", email: "Email", allergies: "Allergies", insurance: "Insurance", address: "Address"});
  Object.assign(T.hi || (T.hi = {}), {open: "खोलें", pickPatient: "मरीज़", pickHint: "नाम, MRN या मोबाइल लिखें",
    bookAppt: "अपॉइंटमेंट बुक करें", newVisit: "विज़िट नोट", prescribe: "दवा लिखें", orderLab: "लैब टेस्ट", admit: "भर्ती करें",
    newBill: "नया बिल", tokenFor: "ओपीडी टोकन", complaint: "शिकायत", diagnosis: "निदान", notes: "नोट्स", save: "सेव करें",
    pending: "बाकी पर्चे", dispense: "दवा दें", days: "दिन", food: "खाना", pattern: "खुराक (सु-दो-रा)", pay: "भुगतान लें",
    checkIn: "चेक-इन", complete: "पूरा", cancel: "रद्द", transfer: "ट्रांसफ़र", discharge: "छुट्टी", reason: "कारण",
    summary: "डिस्चार्ज सारांश", working: "काम हो रहा है…", saved: "सेव हो गया", choosePatient: "पहले मरीज़ चुनें"});
  Object.assign(T.mr || (T.mr = {}), {open: "उघडा", pickPatient: "रुग्ण", pickHint: "नाव, MRN किंवा मोबाइल लिहा",
    bookAppt: "अपॉइंटमेंट बुक करा", prescribe: "औषध लिहा", admit: "दाखल करा", newBill: "नवीन बिल", save: "सेव्ह करा",
    dispense: "औषध द्या", pay: "पैसे घ्या", checkIn: "चेक-इन", discharge: "डिस्चार्ज", choosePatient: "आधी रुग्ण निवडा"});

  const $ = id => document.getElementById(id);
  const can = (...roles) => me.role === "admin" || roles.includes(me.role);
  const post = (url, body) => api(url, {method: "POST", body: JSON.stringify(body || {})});
  const formData = el => { const d = Object.fromEntries(new FormData(el)); Object.keys(d).forEach(k => d[k] === "" && delete d[k]); return d; };
  const say = (id, text, ok) => { const el = $(id); if (el) el.innerHTML = `<p class="${ok ? "ok-msg" : "error"}">${h(text)}</p>`; };
  const localDate = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const dt = s => s ? h(String(s).replace("T", " ").slice(0, 16)) : "";
  const METHODS = MARKET.code === "IN" ? ["cash", "upi", "card", "net_banking", "cheque", "insurance"]
                                       : ["card", "cash", "apple_pay", "bank_transfer", "insurance"];
  const NEEDS_REF = ["upi", "net_banking", "cheque", "bank_transfer"];

  // Run an async action with the button disabled, so a double tap can't submit twice
  async function busy(btn, fn) {
    if (btn && btn.disabled) return;
    const label = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = t("working"); }
    try { return await fn(); } finally { if (btn) { btn.disabled = false; btn.innerHTML = label; } }
  }
  window.busy = busy;

  // ---------------------------------------------------------------- patient picker (shared)
  function patientPicker(id, label) {
    return `<div class="picker"><label>${label || t("pickPatient")}</label>
      <input id="${id}_q" placeholder="${t("pickHint")}" autocomplete="off"><input type="hidden" id="${id}">
      <div class="pick-list" id="${id}_list"></div><div class="pick-sel" id="${id}_sel"></div></div>`;
  }
  function bindPicker(id, onPick) {
    const q = $(id + "_q"), list = $(id + "_list"), sel = $(id + "_sel");
    let timer = null, seq = 0;
    const choose = p => {
      $(id).value = p.id; q.value = ""; list.innerHTML = "";
      sel.innerHTML = `<b>${h(p.first_name + " " + p.last_name)}</b> · ${h(p.mrn)}${p.phone ? " · " + h(p.phone) : ""}
        ${p.allergies ? ` <span class="pill bad">${h(p.allergies)}</span>` : ""} <a href="#" data-clear>${t("change")}</a>`;
      sel.querySelector("[data-clear]").onclick = e => { e.preventDefault(); $(id).value = ""; sel.innerHTML = ""; q.focus(); };
      if (onPick) onPick(p);
    };
    q.addEventListener("input", () => {
      clearTimeout(timer);
      const term = q.value.trim();
      if (term.length < 2) { list.innerHTML = ""; return; }
      timer = setTimeout(async () => {
        const mine = ++seq;
        const rows = await api("/api/patients?limit=8&q=" + encodeURIComponent(term)).catch(() => []);
        if (mine !== seq) return;  // a newer search is on its way
        list.innerHTML = rows.length ? rows.map((p, i) => `<button type="button" data-i="${i}">${h(p.first_name + " " + p.last_name)}
            <span class="muted">· ${h(p.mrn)}${p.phone ? " · " + h(p.phone) : ""}</span></button>`).join("")
          : `<div class="muted" style="padding:8px">${t("none")}</div>`;
        list.querySelectorAll("button").forEach(b => b.onclick = () => choose(rows[+b.dataset.i]));
      }, 250);
    });
    q.addEventListener("keydown", e => { if (e.key === "Escape") list.innerHTML = ""; });
    if (window.ctxCarry && window.ctxPatient) choose(window.ctxPatient);
    return {choose, id: () => +$(id).value || null};
  }
  window.patientPicker = patientPicker;
  window.bindPicker = bindPicker;
  const needPatient = (picker, msgId) => { const id = picker.id(); if (!id) say(msgId, t("choosePatient")); return id; };

  // ---------------------------------------------------------------- patients
  views.patients = async function (v) {
    v.innerHTML = `<div class="card"><div class="row"><input id="q" placeholder="${t("search")}: name, MRN, ${h(MARKET.id_label.en || "ID")}, phone">
        <button id="qb">${t("search")}</button></div><div id="plist" class="section"></div></div>
      <div id="pcard" class="section"></div>
      ${can("receptionist", "doctor", "nurse") ? `<div class="card section"><h3>${t("register")}</h3><form id="pf" class="row">
        <div><label>${t("first")} *</label><input name="first_name" required></div><div><label>${t("last")} *</label><input name="last_name" required></div>
        <div><label>${t("eid")}</label><input name="${MARKET.id_field}" placeholder="${MARKET.code === "IN" ? "XX-XXXX-XXXX-XXXX" : "784-YYYY-NNNNNNN-C"}"></div>
        ${MARKET.code === "IN" ? `<div><label>Aadhaar (only last 4 digits are kept)</label><input name="aadhaar" inputmode="numeric" maxlength="14"></div>` : ""}
        <div><label>${t("phone")}</label><input name="phone" inputmode="tel" placeholder="${MARKET.phone_hint}"></div>
        <div><label>${t("dob")}</label><input name="dob" type="date" max="${localDate()}"></div>
        <div><label>${t("gender")}</label><select name="gender"><option value="M">M</option><option value="F">F</option></select></div>
        <div><label>${t("allergies")}</label><input name="allergies" placeholder="e.g. penicillin"></div>
        <div><label>${t("language")}</label><select name="preferred_language">${MARKET.languages.map(l => `<option>${l}</option>`).join("")}</select></div>
        <button>${t("register")}</button></form><div id="pmsg"></div></div>` : ""}`;
    const load = async () => {
      const rows = await api("/api/patients?q=" + encodeURIComponent($("q").value.trim()));
      $("plist").innerHTML = table(rows, [["MRN", "mrn"], ["Name", r => `<a href="#" data-p="${r.id}">${h(r.first_name + " " + r.last_name)}</a>`],
        [t("phone"), "phone"], ["Age", r => r.dob ? String(Math.floor((Date.now() - new Date(r.dob)) / 3.15576e10)) : ""],
        ["", r => `<button class="secondary" data-p="${r.id}">${t("open")}</button>`]]);
      $("plist").querySelectorAll("[data-p]").forEach(b => b.onclick = e => { e.preventDefault(); openPatient(+b.dataset.p); });
    };
    $("qb").onclick = load;
    $("q").addEventListener("keydown", e => { if (e.key === "Enter") load(); });
    await load();
    const pf = $("pf");
    if (pf) pf.onsubmit = async e => { e.preventDefault();
      await busy(pf.querySelector("button"), async () => {
        try { const p = await post("/api/patients", formData(pf)); say("pmsg", `${p.mrn} ✓`, true); pf.reset(); await load(); await openPatient(p.id); }
        catch (err) { say("pmsg", err.message); } }); };
    if (window.ctxCarry && window.ctxPatient) openPatient(window.ctxPatient.id);
  };

  async function openPatient(pid) {
    const p = await api(`/api/patients/${pid}`);
    window.ctxPatient = p;
    const box = $("pcard");
    const enc = p.encounters || [], adm = p.active_admission_id ? [p.active_admission_id] : [];
    box.innerHTML = `<div class="card">
      <div class="pt-head"><h2>${h(p.first_name + " " + p.last_name)}</h2><span class="muted">${h(p.mrn)}</span>
        ${p.allergies ? `<span class="pill bad">Allergy: ${h(p.allergies)}</span>` : ""}${adm.length ? `<span class="pill warn">Admitted</span>` : ""}</div>
      <div class="kv">
        <div><span>Age / sex</span>${p.age ?? "—"} / ${h(p.gender || "—")}</div><div><span>${t("phone")}</span>${h(p.phone || "—")}</div>
        <div><span>${h(MARKET.id_label.en || "ID")}</span>${h(p[MARKET.id_field] || "—")}</div>
        ${MARKET.code === "IN" ? `<div><span>Aadhaar</span>${h(p.aadhaar_masked || "—")}</div>` : ""}
        <div><span>${t("insurance")}</span>${h(p.insurer_name || (p.insurer_id ? "#" + p.insurer_id : "Self-pay"))}${p.policy_number ? " · " + h(p.policy_number) : ""}</div>
        <div><span>${t("language")}</span>${h({en: "English", ar: "العربية", hi: "हिन्दी", mr: "मराठी"}[p.preferred_language] || p.preferred_language || "—")}</div>
      </div>
      <div class="actions section">
        ${can("receptionist", "nurse", "doctor") ? `<button data-go="appointments">${t("bookAppt")}</button>` : ""}
        ${can("receptionist", "nurse") ? `<button data-go="queue">${t("tokenFor")}</button>` : ""}
        ${can("doctor", "nurse") ? `<button data-act="visit">${t("newVisit")}</button>` : ""}
        ${can("doctor") ? `<button data-go="pharmacy">${t("prescribe")}</button><button data-go="lab">${t("orderLab")}</button>` : ""}
        ${can("doctor", "nurse") && !adm.length ? `<button data-go="beds">${t("admit")}</button>` : ""}
        ${adm.length && can("billing", "receptionist", "doctor", "nurse") ? `<button data-go="ipd">${t("ipd")}</button>` : ""}
        ${can("billing", "receptionist") ? `<button data-go="billing">${t("newBill")}</button>` : ""}
      </div><div id="visitBox"></div>
      ${p.appointments && p.appointments.length ? `<h3 class="section">${t("appointments")}</h3>${table(p.appointments.slice(0, 6), [["When", r => dt(r.start_time)], ["Doctor", "doctor_name"], [t("status"), r => `<span class="pill">${h(r.status)}</span>`]])}` : ""}
      ${enc.length ? `<h3 class="section">Visits</h3>${table(enc.slice(0, 6), [["Date", r => dt(r.created_at)], [t("complaint"), "chief_complaint"], [t("diagnosis"), "diagnosis_text"], ["ICD-10", "icd10_codes"], ["", r => r.is_mlc ? `<span class="pill bad">MLC ${h(r.mlc_number)}</span>` : ""]])}` : ""}
    </div>`;
    box.querySelectorAll("[data-go]").forEach(b => b.onclick = () => go(b.dataset.go, p));
    const vb = box.querySelector('[data-act="visit"]');
    if (vb) vb.onclick = () => visitForm(p);
    box.scrollIntoView({behavior: "smooth", block: "start"});
  }

  function visitForm(p) {
    $("visitBox").innerHTML = `<form id="vf" class="card section"><div class="row">
        <div style="flex:2"><label>${t("complaint")} *</label><input name="chief_complaint" required></div>
        <div style="flex:2"><label>${t("diagnosis")}</label><input name="diagnosis_text"></div>
        <div><label>Type</label><select name="encounter_type"><option>outpatient</option><option>emergency</option><option>inpatient</option></select></div></div>
        <label class="section">${t("notes")}</label><textarea name="notes" rows="2"></textarea>
        <button class="section">${t("save")}</button><div id="vmsg"></div></form>`;
    $("vf").onsubmit = async e => { e.preventDefault();
      await busy($("vf").querySelector("button"), async () => {
        try {
          const r = await post(`/api/patients/${p.id}/encounters`, formData($("vf")));
          const icd = (r.icd10_suggestions || []).slice(0, 4).map(s => `<span class="pill">${h(s.code)} ${h(s.description || "")}</span>`).join(" ");
          $("vmsg").innerHTML = `<p class="ok-msg">${t("saved")} ✓</p>${icd ? `<p class="muted">Suggested ICD-10: ${icd}</p>` : ""}
            ${r.mlc_suggestion ? `<p class="pill bad">⚠ ${h(r.mlc_suggestion.message)}</p> <button type="button" id="mlcNow">${t("markMlc")}</button>` : ""}`;
          const m = $("mlcNow");
          if (m) m.onclick = () => busy(m, async () => { const x = await post(`/api/encounters/${r.id}/mlc`); say("vmsg", "MLC " + x.mlc_number, true); });
        } catch (err) { say("vmsg", err.message); } }); };
  }

  // ---------------------------------------------------------------- appointments
  views.appointments = async function (v) {
    v.innerHTML = `<div class="card"><h3>${t("findSlots")}</h3><div class="row">
        <div style="flex:2">${patientPicker("apPt")}</div>
        <div style="flex:3"><label>${t("symptoms")}</label><input id="sym" placeholder="e.g. sore throat and fever for 2 days"></div>
        <button id="find">${t("findSlots")}</button></div><div id="slots" class="section"></div></div>
      <div class="card section"><div class="toolbar-row"><h3>${t("appointments")}</h3>
        <input type="date" id="day" value="${localDate()}" style="max-width:180px"></div><div id="amsg"></div><div id="alist" class="section"></div></div>`;
    const picker = bindPicker("apPt");
    const loadDay = async () => {
      const rows = await api("/api/appointments?date=" + $("day").value);
      const acts = r => ({booked: ["checked_in", "no_show", "cancelled"], checked_in: ["completed", "cancelled"]}[r.status] || []);
      const label = {checked_in: t("checkIn"), completed: t("complete"), no_show: t("noShowBtn"), cancelled: t("cancel")};
      $("alist").innerHTML = table(rows, [["Time", r => h(r.start_time.slice(11, 16))], ["Patient", "patient_name"], ["Doctor", "doctor_name"],
        [t("status"), r => `<span class="pill ${r.status === "completed" ? "ok" : r.status === "booked" ? "" : r.status === "checked_in" ? "warn" : "bad"}">${h(r.status)}</span>`],
        ["No-show", r => r.no_show_risk == null ? "" : `<span class="pill ${r.no_show_risk >= .35 ? "high" : r.no_show_risk >= .18 ? "medium" : "low"}">${Math.round(r.no_show_risk * 100)}%</span>`],
        ["", r => can("receptionist", "nurse", "doctor") ? `<div class="actions">${acts(r).map(s => `<button class="secondary" data-a="${r.id}" data-s="${s}">${label[s]}</button>`).join("")}</div>` : ""]]);
      $("alist").querySelectorAll("button[data-a]").forEach(b => b.onclick = () => busy(b, async () => {
        try {
          if (b.dataset.s === "checked_in") {
            const tok = await post(`/api/appointments/${b.dataset.a}/check-in`);
            say("amsg", `${t("checkIn")} ✓ · Token ${tok.label} · ~${tok.wait_minutes} min`, true);
            if (confirm(`Print token ${tok.label}?`)) printDoc("token", tok.id);
          } else {
            if (b.dataset.s === "cancelled" && !confirm(t("cancel") + "?")) return;
            await post(`/api/appointments/${b.dataset.a}/status`, {status: b.dataset.s});
          }
          await loadDay();
        } catch (err) { say("amsg", err.message); } }));
    };
    $("day").onchange = loadDay;
    await loadDay();
    $("find").onclick = () => busy($("find"), async () => {
      const box = $("slots");
      try {
        const r = await api("/api/appointments/slots?symptoms=" + encodeURIComponent($("sym").value));
        const tri = r.triage ? `<p><span class="pill ${r.triage.level <= 2 ? "bad" : r.triage.level == 3 ? "warn" : "ok"}">${h(r.triage.label)}</span> → ${h(r.department || "")} · ${h(r.triage.advice)}</p>` : "";
        box.innerHTML = tri + table(r.slots, [["When", r => dt(r.start_time)], ["Doctor", "doctor_name"], ["Languages", r => h((r.languages || []).join(", "))], ["Fee", r => aed(r.fee)],
          ["", r => `<button data-doc="${r.doctor_id}" data-start="${h(r.start_time)}">${t("book")}</button>`]]);
        box.querySelectorAll("button[data-doc]").forEach(b => b.onclick = () => busy(b, async () => {
          const pid = needPatient(picker, "amsg");
          if (!pid) { box.insertAdjacentHTML("afterbegin", `<p class="error">${t("choosePatient")}</p>`); return; }
          try {
            const a = await post("/api/appointments", {patient_id: pid, doctor_id: +b.dataset.doc, start_time: b.dataset.start, reason: $("sym").value});
            box.innerHTML = `<p class="ok-msg">✓ #${a.id} · ${dt(a.start_time)} · no-show risk ${Math.round(a.no_show.probability * 100)}% (${h(a.no_show.band)})</p>`;
            $("day").value = a.start_time.slice(0, 10); await loadDay();
          } catch (err) { box.insertAdjacentHTML("afterbegin", `<p class="error">${h(err.message)}</p>`); } }));
      } catch (err) { box.innerHTML = `<p class="error">${h(err.message)}</p>`; } });
  };

  // ---------------------------------------------------------------- beds & admissions
  views.beds = async function (v) {
    const [o, beds, adms, pkgs] = await Promise.all([api("/api/beds/occupancy"), api("/api/beds"), api("/api/admissions"),
      api("/api/packages").catch(() => [])]);
    const insurers = can("doctor", "nurse") ? await api("/api/billing/insurers").catch(() => []) : [];
    v.innerHTML = `<div class="grid"><div class="card"><h3>${t("occupancy")}</h3><div class="kpi">${Math.round(o.occupancy_rate * 100)}% <small>${o.occupied}/${o.total_beds}</small></div><div class="bar"><span style="width:${o.occupancy_rate * 100}%"></span></div></div>
        <div class="card"><h3>${t("forecast")}</h3><div class="kpi">${Math.round(o.forecast_24h.projected_rate * 100)}%</div><p class="muted">+${o.forecast_24h.expected_admissions} / −${o.forecast_24h.expected_discharges} ${o.forecast_24h.alert ? '<span class="pill bad">≥90%</span>' : ""}</p></div></div>
      ${can("doctor", "nurse") ? `<form class="card section" id="admForm"><h3>${t("admit")}</h3><div class="row">
          <div style="flex:2">${patientPicker("admPt")}</div>
          <div style="flex:2"><label>${t("reason")} *</label><input name="reason" required></div>
          <div><label>${t("ward")}</label><select name="ward_type"><option value="">AI: choose for me</option>${["general", "private", "icu", "maternity", "pediatric", "isolation"].map(w => `<option>${w}</option>`).join("")}</select></div></div>
        <div class="row section">
          <div><label>${t("payer")}</label><select name="payer"><option value="">Auto (patient's insurance)</option><option value="self">Self-pay</option>
            ${insurers.map(i => `<option value="ins:${i.id}">${h(i.name)}</option>`).join("")}</select></div>
          ${pkgs.length ? `<div><label>${t("pkg")}</label><select name="package_id"><option value="">—</option>${pkgs.map(p => `<option value="${p.id}">${h(p.code)} · ${aed(p.price)}</option>`).join("")}</select></div>` : ""}
          ${MARKET.code === "IN" ? `<div><label><input type="checkbox" name="is_mlc" value="1" style="width:auto"> Medico-legal case (MLC)</label><input name="police_station" placeholder="Police station"></div>` : ""}
          <button>${t("admit")}</button></div><div id="admMsg"></div></form>` : ""}
      <div class="card section"><h3>${t("admitted")}</h3>${table(adms, [["IP No.", r => "ADM-" + r.id], ["Patient", "patient_name"], ["Ward / bed", r => h(r.ward_name + " · " + r.bed_no)],
          ["Since", r => dt(r.admitted_at)], ["", r => r.is_mlc ? '<span class="pill bad">MLC</span>' : ""],
          ["", r => `<div class="actions">${can("doctor", "nurse") ? `<button class="secondary" data-tr="${r.id}">${t("transfer")}</button><button data-dc="${r.id}">${t("discharge")}</button>` : ""}
            ${printBtn("interim", r.id, "🖨 " + t("interim"))}</div>`]])}<div id="dcBox"></div></div>
      <div class="card section"><h3>${t("beds")}</h3>${table(beds, [["Ward", "ward_name"], ["Bed", "bed_no"], ["Type", "ward_type"],
          [t("status"), r => `<span class="pill ${r.status === "available" ? "ok" : r.status === "occupied" ? "bad" : "warn"}">${h(r.status)}</span>`], ["Patient", "patient_name"],
          ["", r => can("nurse") && ["cleaning", "maintenance"].includes(r.status) ? `<button class="secondary" data-ready="${r.id}">Mark ready</button>` : ""]])}</div>`;
    const af = $("admForm");
    if (af) {
      const picker = bindPicker("admPt");
      af.onsubmit = async e => { e.preventDefault();
        const pid = needPatient(picker, "admMsg"); if (!pid) return;
        const d = formData(af); d.patient_id = pid;
        if (d.payer && d.payer.startsWith("ins:")) { d.insurer_id = +d.payer.slice(4); d.payer = "insurance"; }
        if (d.package_id) d.package_id = +d.package_id;
        d.is_mlc = !!d.is_mlc;
        await busy(af.querySelector("button"), async () => {
          try { const a = await post("/api/admissions", d); window.ctxCarry = false;
            await reload(`${t("admit")} ✓ ADM-${a.id} · ${a.payer}${a.mlc_number ? " · " + a.mlc_number : ""}`); }
          catch (err) { say("admMsg", err.message); } }); };
    }
    v.querySelectorAll("[data-ready]").forEach(b => b.onclick = () => busy(b, async () => { await post(`/api/beds/${b.dataset.ready}/status`, {status: "available"}); await reload("✓"); }));
    v.querySelectorAll("[data-tr]").forEach(b => b.onclick = async () => {
      const free = beds.filter(x => x.status === "available");
      $("dcBox").innerHTML = `<form class="card section" id="trForm"><h3>${t("transfer")} ADM-${b.dataset.tr}</h3><div class="row">
        <div><select name="bed_id">${free.map(x => `<option value="${x.id}">${h(x.ward_name)} · ${h(x.bed_no)}</option>`).join("")}</select></div>
        <div><input name="reason" placeholder="${t("reason")}"></div><button>${t("transfer")}</button></div><div id="trMsg"></div></form>`;
      $("trForm").onsubmit = async e => { e.preventDefault(); const d = formData($("trForm")); d.bed_id = +d.bed_id;
        await busy($("trForm").querySelector("button"), async () => {
          try { await post(`/api/admissions/${b.dataset.tr}/transfer`, d); await reload(`${t("transfer")} ✓ ADM-${b.dataset.tr}`); } catch (err) { say("trMsg", err.message); } }); };
    });
    v.querySelectorAll("[data-dc]").forEach(b => b.onclick = async () => {
      const aid = b.dataset.dc;
      const ib = await api(`/api/admissions/${aid}/interim-bill`).catch(() => null);
      $("dcBox").innerHTML = `<form class="card section" id="dcForm"><h3>${t("discharge")} ADM-${aid}</h3>
        ${ib ? `<p class="muted">Bill so far ${aed(ib.total)} · deposits ${aed(ib.deposits.available)} · ${ib.balance >= 0 ? "to collect " + aed(ib.balance) : "refund " + aed(-ib.balance)}</p>` : ""}
        <label>${t("summary")}</label><textarea name="discharge_summary" rows="3" placeholder="Course in hospital, condition at discharge, follow-up"></textarea>
        <div class="row section"><div><label>${t("icd")}</label><input name="icd10_codes" placeholder="e.g. A90, K35.8"></div><button>${t("discharge")}</button></div>
        <div id="dcMsg"></div></form>`;
      $("dcForm").scrollIntoView({behavior: "smooth"});
      $("dcForm").onsubmit = async e => { e.preventDefault(); const d = formData($("dcForm"));
        if (d.icd10_codes) d.icd10_codes = d.icd10_codes.split(/[,\s]+/).filter(Boolean);
        if (!confirm(`${t("discharge")} ADM-${aid}?`)) return;
        await busy($("dcForm").querySelector("button"), async () => {
          try {
            const r = await post(`/api/admissions/${aid}/discharge`, d);
            const inv = r.invoice;
            $("dcBox").innerHTML = `<div class="card section"><p class="ok-msg">${t("discharge")} ✓</p>
              ${inv ? `<p>${h(inv.invoice_no)} · ${aed(inv.total)} · insurer ${aed(inv.insurer_share)} · patient due ${aed(inv.patient_due)}
                ${inv.deposit_applied ? ` · deposit used ${aed(inv.deposit_applied)}` : ""}${inv.refund_due ? ` · <b>refund ${aed(inv.refund_due)}</b>` : ""}</p>` : ""}
              <div class="actions">${inv ? printBtn("bill", inv.id, "🖨 Bill") : ""}${printBtn("discharge", aid, "🖨 " + t("summary"))}</div></div>`;
          } catch (err) { say("dcMsg", err.message); } }); };
    });
  };

  // ---------------------------------------------------------------- pharmacy
  const PATTERNS = ["1-0-1", "1-0-0", "0-0-1", "1-1-1", "0-1-0", "1-1-1-1", "0-0-0-1"];
  views.pharmacy = async function (v) {
    const meds = await api("/api/pharmacy/medicines");
    const f = can("pharmacist") ? await api("/api/pharmacy/forecast").catch(() => null) : null;
    const rxList = await api("/api/pharmacy/prescriptions?status=pending").catch(() => []);
    v.innerHTML = `${can("doctor") ? `<form class="card" id="rxForm"><h3>${t("prescribe")}</h3>${patientPicker("rxPt")}
        <div id="rxRows"></div><button type="button" class="secondary section" id="rxAdd">${t("addLine")}</button>
        <div id="rxOverride"></div><div class="section"><button>${t("prescribe")}</button></div><div id="rxMsg"></div></form>` : ""}
      <div class="card ${can("doctor") ? "section" : ""}"><h3>${t("pending")}</h3>${table(rxList, [["#", "id"], ["Patient", "patient_name"], ["Date", r => dt(r.created_at)],
          ["", r => `<div class="actions"><button class="secondary" data-rx="${r.id}">${t("open")}</button>${printBtn("prescription", r.id)}</div>`]])}<div id="rxBox"></div></div>
      ${f ? `<div class="card section"><h3>${t("reorder")}</h3>${table(f.filter(x => x.needs_reorder || x.expiring_within_60_days), [["Medicine", "name"], ["Stock", "stock_qty"], ["Days of cover", "days_of_cover"], ["Order qty", r => `<b>${h(r.suggested_reorder_qty)}</b>`], ["", r => r.expiring_within_60_days ? '<span class="pill warn">expiry ≤60d</span>' : ""]])}</div>` : ""}
      <div class="card section"><h3>${t("pharmacy")}</h3>${table(meds, [["Code", "code"], ["Name", "name"], ["Generic", "generic_name"], ["Stock", r => `<span class="${r.stock_qty <= r.reorder_level ? "pill bad" : ""}">${h(r.stock_qty)}</span>`],
          [MARKET.code === "IN" ? "MRP" : "Price", r => aed(r.unit_price)],
          ...(MARKET.code === "IN" ? [["Schedule", r => `<span class="pill ${["H1", "X"].includes(r.schedule) ? "bad" : r.schedule === "H" ? "warn" : ""}">${h(r.schedule || "OTC")}</span>`]] : []),
          ["Expiry", "expiry_date"]])}</div>`;
    const rf = $("rxForm");
    if (rf) {
      const picker = bindPicker("rxPt");
      const addRow = () => {
        const div = document.createElement("div"); div.className = "rx-row";
        div.innerHTML = `<div><label>Medicine *</label><select name="medicine_id" required><option value="">— choose medicine —</option>${meds.map(m => `<option value="${m.id}" data-form="${h(m.form || "")}">${h(m.name)}${m.stock_qty <= 0 ? " (out of stock)" : ""}</option>`).join("")}</select></div>
          <div><label>${t("pattern")}</label><select name="dose_pattern">${PATTERNS.map(p => `<option>${p}</option>`).join("")}<option value="">other</option></select></div>
          <div><label>${t("food")}</label><select name="food_timing"><option value="after">after food</option><option value="before">before food</option><option value="any">any time</option><option value="empty_stomach">empty stomach</option><option value="bedtime">bedtime</option></select></div>
          <div><label>${t("days")}</label><input name="duration_days" type="number" min="1" value="5"></div>
          <div><label>Qty</label><input name="quantity" type="number" min="1" placeholder="auto"></div>
          <div><label>${t("instructions")}</label><input name="instructions"></div>
          <button type="button" class="secondary" title="remove">✕</button>`;
        div.querySelector("button").onclick = () => div.remove();
        $("rxRows").appendChild(div);
      };
      addRow();
      $("rxAdd").onclick = addRow;
      rf.onsubmit = async e => { e.preventDefault();
        const pid = needPatient(picker, "rxMsg"); if (!pid) return;
        const items = [...rf.querySelectorAll(".rx-row")].map(row => {
          const it = {}; row.querySelectorAll("select, input").forEach(el => { if (el.value !== "") it[el.name] = el.value; });
          if (!it.medicine_id) return null;
          it.medicine_id = +it.medicine_id; if (it.duration_days) it.duration_days = +it.duration_days; if (it.quantity) it.quantity = +it.quantity;
          if (!it.dose_pattern) it.quantity = it.quantity || 1;
          return it; });
        if (items.includes(null) || !items.length) return say("rxMsg", "Choose a medicine on every line (or remove the empty line)");
        const body = {patient_id: pid, items};
        const ov = $("rxOverrideReason"); if (ov && ov.value.trim()) body.override_reason = ov.value.trim();
        await busy(rf.querySelector("button:not([type])"), async () => {
          try {
            const rx = await post("/api/pharmacy/prescriptions", body);
            $("rxOverride").innerHTML = "";
            $("rxMsg").innerHTML = `<p class="ok-msg">Rx #${rx.id} ✓ ${rx.warnings.length ? `· ${rx.warnings.length} warning(s)` : ""}</p>
              ${rx.warnings.map(w => `<p class="pill warn">${h(w.message)}</p>`).join(" ")} ${printBtn("prescription", rx.id, "🖨 " + t("prescribe"))}`;
            $("rxRows").innerHTML = ""; addRow();
          } catch (err) {
            if (/safety check/i.test(err.message)) {
              $("rxOverride").innerHTML = `<div class="section"><p class="error">${h(err.message.split(" — ")[0])}</p>
                <label>${t("override")}</label><input id="rxOverrideReason" placeholder="e.g. allergy confirmed as intolerance only"></div>`;
              say("rxMsg", "Blocked by the safety check. Change the medicine, or give a reason and submit again.");
            } else say("rxMsg", err.message);
          } }); };
    }
    v.querySelectorAll("[data-rx]").forEach(b => b.onclick = () => openRx(+b.dataset.rx, v));
    if (window.ctxRx) { const id = window.ctxRx; window.ctxRx = null; openRx(id, v); }
  };

  async function openRx(id, v) {
    const rx = await api(`/api/pharmacy/prescriptions/${id}`);
    const warn = rx.warnings ? (JSON.parse(rx.warnings).warnings || []) : [];
    $("rxBox").innerHTML = `<div class="section"><h3>Rx #${rx.id} · ${h(rx.patient_name || "")}</h3>
      ${rx.patient_allergies ? `<p class="pill bad">Allergy: ${h(rx.patient_allergies)}</p>` : ""}
      ${warn.map(w => `<p class="pill warn">${h(w.message)}</p>`).join(" ")}
      ${table(rx.items, [["Medicine", r => h(r.name + " " + (r.strength || ""))], ["Dose", r => h(r.dose_pattern || r.frequency || r.dose || "")], [t("days"), "duration_days"], ["Qty", "quantity"],
        ["Stock", r => `<span class="${r.stock_qty < (r.quantity || 1) ? "pill bad" : ""}">${h(r.stock_qty)}</span>`], ["", r => r.schedule && r.schedule !== "OTC" ? `<span class="pill warn">Sch. ${h(r.schedule)}</span>` : ""]])}
      ${can("pharmacist") && rx.status === "pending" ? `<button class="section" id="dispBtn">${t("dispense")}</button>` : `<p class="muted">${h(rx.status)}</p>`}<div id="dispMsg"></div></div>`;
    const db_ = $("dispBtn");
    if (db_) db_.onclick = () => busy(db_, async () => {
      try {
        const r = await post(`/api/pharmacy/prescriptions/${id}/dispense`);
        $("dispMsg").innerHTML = `<p class="ok-msg">${t("dispense")} ✓ ${r.invoice ? `· ${h(r.invoice.invoice_no)} · ${aed(r.invoice.total)}` : r.charges_posted ? "· added to the in-patient bill" : ""}</p>
          ${r.batches && r.batches.some(b => b.batch_no) ? `<p class="muted">Batches: ${r.batches.map(b => h(`${b.batch_no} ×${b.quantity}`)).join(", ")}</p>` : ""}
          ${r.invoice ? printBtn("bill", r.invoice.id, "🖨 Bill") : ""}`;
        db_.remove();
      } catch (err) { say("dispMsg", err.message); } });
    $("rxBox").scrollIntoView({behavior: "smooth", block: "nearest"});
  }

  // ---------------------------------------------------------------- billing
  views.billing = async function (v) {
    const status = sessionStorage.getItem("hms_inv_status") || "";
    const [inv, svcs] = await Promise.all([api("/api/billing/invoices" + (status ? "?status=" + status : "")), api("/api/billing/services").catch(() => [])]);
    v.innerHTML = `<form class="card" id="invForm"><h3>${t("newBill")}</h3>${patientPicker("invPt")}
        <label class="section">${t("services")}</label>
        <div class="tablewrap" style="max-height:220px;overflow-y:auto;border:1px solid var(--line);border-radius:8px;padding:6px 10px">
          ${svcs.map(s => `<label style="display:flex;gap:8px;align-items:center;color:var(--ink);font-size:13px;margin:4px 0"><input type="checkbox" name="svc" value="${h(s.code)}" style="width:auto">
            <span style="flex:1">${h(s.description)}</span><span class="muted">${aed(s.price)}</span></label>`).join("")}</div>
        <div class="section"><button>${t("newBill")}</button></div><div id="invMsg"></div></form>
      <div class="card section"><div class="toolbar-row"><h3>${t("invoices")}</h3>
        <select id="invStatus" style="max-width:180px">${[["", t("allStatuses")], ["issued", t("unpaid")], ["partially_paid", "partially paid"], ["paid", "paid"], ["void", "void"]]
          .map(([k, l]) => `<option value="${k}" ${k === status ? "selected" : ""}>${h(l)}</option>`).join("")}</select></div>
        ${table(inv, [["No.", "invoice_no"], ["Patient", "patient_name"], ["Total", r => aed(r.total)], ["Insurer", r => r.insurer_share ? aed(r.insurer_share) + (r.insurer_name ? " · " + h(r.insurer_name) : "") : ""],
          ["Patient", r => aed(r.patient_share)], [t("status"), r => `<span class="pill ${r.status === "paid" ? "ok" : r.status === "void" ? "" : "warn"}">${h(r.status)}</span>`],
          ["", r => `<div class="actions">${["issued", "partially_paid"].includes(r.status) ? `<button data-pay="${r.id}">${t("pay")}</button>` : ""}
            ${printBtn("bill", r.id)}${r.insurer_id ? `<button class="secondary" data-check="${r.id}">${t("claimCheck")}</button>` : ""}
            ${can("billing") && r.status === "issued" && !r.paid_amount ? `<button class="secondary" data-void="${r.id}">${t("voidBill")}</button>` : ""}</div>`]])}
        <div id="cc" class="section"></div></div>`;
    const picker = bindPicker("invPt");
    $("invStatus").onchange = e => { sessionStorage.setItem("hms_inv_status", e.target.value); views.billing(v); };
    $("invForm").onsubmit = async e => { e.preventDefault();
      const pid = needPatient(picker, "invMsg"); if (!pid) return;
      const items = [...$("invForm").querySelectorAll('input[name="svc"]:checked')].map(c => ({service_code: c.value}));
      if (!items.length) return say("invMsg", "Tick at least one service");
      await busy($("invForm").querySelector("button"), async () => {
        try { const r = await post("/api/billing/invoices", {patient_id: pid, items}); window.ctxInvoice = r.id; window.ctxCarry = false;
          await reload(`${r.invoice_no} ✓ · ${aed(r.total)}`); }
        catch (err) { say("invMsg", err.message); } }); };
    v.querySelectorAll("[data-pay]").forEach(b => b.onclick = () => payForm(+b.dataset.pay, v));
    v.querySelectorAll("[data-void]").forEach(b => b.onclick = () => busy(b, async () => {
      const reason = prompt("Reason for voiding this bill?"); if (!reason) return;
      try { await post(`/api/billing/invoices/${b.dataset.void}/void`, {reason}); await reload(`${t("voidBill")} ✓`); } catch (err) { say("invMsg", err.message); } }));
    v.querySelectorAll("[data-check]").forEach(b => b.onclick = () => busy(b, async () => {
      const r = await api(`/api/billing/invoices/${b.dataset.check}/claim-check`);
      $("cc").innerHTML = `<p><span class="pill ${r.ready ? "ok" : "bad"}">${r.ready ? "Ready to submit" : "Fix before submitting"}</span></p>` + table(r.issues, [["Field", "field"], ["Issue", "message"]]); }));
    if (window.ctxInvoice) { const id = window.ctxInvoice; window.ctxInvoice = null; payForm(id, v); }
  };

  async function payForm(id, v) {
    const inv = await api(`/api/billing/invoices/${id}`);
    $("cc").innerHTML = `<form class="card" id="payForm"><h3>${h(inv.invoice_no)} · ${h(inv.patient_name || "")}</h3>
      ${table(inv.items, [["Item", "description"], ["Qty", r => h(String(r.quantity))], ["Amount", r => aed(r.line_total * (1 + r.vat_rate))]])}
      <p>Total ${aed(inv.total)}${inv.insurer_share ? ` · insurer ${aed(inv.insurer_share)}` : ""} · paid ${aed(inv.paid_amount)} · <b>patient due ${aed(inv.patient_due)}</b></p>
      ${inv.upi_link ? `<p class="muted">UPI: <a href="${h(inv.upi_link)}">open in a UPI app</a></p>` : ""}
      <div class="row"><div><label>${t("amount")}</label><input name="amount" type="number" step="0.01" min="0.01" value="${inv.patient_due || inv.balance_due}"></div>
        <div><label>${t("method")}</label><select name="method">${METHODS.map(m => `<option value="${m}">${m.replace("_", " ")}</option>`).join("")}</select></div>
        <div><label id="refLbl">${t("reference")}</label><input name="reference"></div><button>${t("pay")}</button></div><div id="payMsg"></div></form>`;
    const pf = $("payForm");
    const syncRef = () => { $("refLbl").textContent = t("reference") + (NEEDS_REF.includes(pf.method.value) ? " *" : ""); };
    pf.method.onchange = syncRef; syncRef();
    pf.onsubmit = async e => { e.preventDefault(); const d = formData(pf); d.amount = +d.amount;
      if (NEEDS_REF.includes(d.method) && !d.reference) return say("payMsg", "Enter the UTR / transaction / cheque number");
      await busy(pf.querySelector("button"), async () => {
        try { const r = await post(`/api/billing/invoices/${id}/payments`, d);
          await reload(`${t("pay")} ✓ ${r.invoice_no} · ${r.status} · due ${aed(r.patient_due)}`);
          $("cc").innerHTML = `<p class="ok-msg">✓ ${h(r.invoice_no)} · ${h(r.status)}</p>${printBtn("bill", id, "🖨 Receipt / bill")}`;
        } catch (err) { say("payMsg", err.message); } }); };
    pf.scrollIntoView({behavior: "smooth", block: "nearest"});
  }
})();
