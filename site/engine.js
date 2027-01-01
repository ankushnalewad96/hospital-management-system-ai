// Conversation engine for the booking call. No network, no keys, no dependencies.
// Engine.start(now) -> state;  Engine.reply(state, text) -> {say, chips, log, end}
(function (root) {
  const SERVICES = {
    checkup: { label: "Check-up", say: "a check-up", price: 400, re: /\bcheck[ -]?ups?\b|\bconsult(ation)?\b|\bexamin|\broutine\b/ },
    cleaning: { label: "Cleaning", say: "a cleaning", price: 1200, re: /\bclean(ing|ed)?\b|\bscaling\b|\bpolish/ },
    toothache: { label: "Toothache visit", say: "a toothache visit", price: 500, re: /\bpain(ful|ing)?\b|\b(tooth ?)?aches?\b|\baching\b|\bhurt(s|ing)?\b|\bsensitiv|\bcavit|\bfilling\b|\bchipped\b|\bbroken\b/ },
    whitening: { label: "Whitening", say: "a whitening session", price: 6000, re: /\bwhiten|\bwhiter\b/ },
    braces: { label: "Braces consultation", say: "a braces consultation", price: 600, re: /\bbraces?\b|\baligners?\b|\bstraighten/ }
  };
  const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];
  const WINDOW = 14;
  const SLOTS = [600, 630, 660, 690, 720, 840, 870, 900, 930, 960, 990, 1020, 1050]; // minutes after midnight
  const rupees = n => "₹" + n.toLocaleString("en-IN");

  // ---------- dates and diary ----------
  const day0 = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  const key = d => d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();
  const gap = (a, b) => Math.round((day0(a) - day0(b)) / 864e5);
  const clock = m => { const h = Math.floor(m / 60), x = m % 60; return (h % 12 || 12) + (x ? ":" + String(x).padStart(2, "0") : "") + (h < 12 ? " am" : " pm"); };
  const ord = n => n + (n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");
  const month = d => MONTHS[d.getMonth()][0].toUpperCase() + MONTHS[d.getMonth()].slice(1);
  const dayName = (d, now) => { const g = gap(d, now); return (g === 0 ? "today, " : g === 1 ? "tomorrow, " : "") + DAYS[d.getDay()] + " the " + ord(d.getDate()) + (d.getMonth() !== now.getMonth() ? " of " + month(d) : ""); };
  // Every slot of a day with its status. Taken slots are invented but stay the same for a given date.
  function diary(date, now) {
    if (date.getDay() === 0) return [];
    const mins = now.getHours() * 60 + now.getMinutes(), today = gap(date, now) === 0;
    return SLOTS.map((t, i) => ({ t, free: (Math.imul(key(date) * 31 + i, 2654435761) >>> 16) % 100 < 52 && !(today && t < mins + 60) }));
  }
  const freeOn = (d, now) => diary(d, now).filter(s => s.free).map(s => s.t);
  function nextOpen(from, now, ok) { for (let i = 0; i <= WINDOW; i++) { const d = addDays(from, i); if (gap(d, now) > WINDOW) break; const f = freeOn(d, now).filter(ok || (() => true)); if (f.length) return d; } return null; }

  // ---------- understanding ----------
  const NUM = { zero: 0, oh: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12 };
  const TENS = { twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90 };
  const norm = s => (" " + s.toLowerCase() + " ").replace(/[’‘]/g, "'").replace(/\b([ap])\.? ?m\b\.?/g, "$1m").replace(/(\d)([ap]m)\b/g, "$1 $2").replace(/(\d)\.(\d\d)(?=\s*[ap]m)/g, "$1:$2").replace(/[^\p{L}\p{M}\p{N}:'+\- ]/gu, " ").replace(/\s+/g, " ").trim();

  function digits(t) {
    let out = "", rep = 1; const w = t.replace(/[-+:]/g, " ").split(" ");
    for (let i = 0; i < w.length; i++) {
      let v = null;
      if (w[i] === "double") { rep = 2; continue; } if (w[i] === "triple") { rep = 3; continue; }
      if (/^\d+$/.test(w[i])) v = w[i];
      else if (w[i] === "o") v = "0";
      else if (w[i] in TENS) { const u = NUM[w[i + 1]]; if (u > 0 && u < 10) { v = String(TENS[w[i]] + u); i++; } else v = String(TENS[w[i]]); }
      else if (w[i] in NUM) v = String(NUM[w[i]]);
      if (v !== null) out += v.repeat(v.length === 1 ? rep : 1);
      rep = 1;
    }
    return out;
  }
  const local = d => d.length === 12 && d.startsWith("91") ? d.slice(2) : d.length === 11 && d[0] === "0" ? d.slice(1) : d;

  function findDate(t, now, asked) {
    let m;
    if (/\bday after tomorrow\b/.test(t)) return addDays(now, 2);
    if (/\btomorrow\b/.test(t)) return addDays(now, 1);
    if (/\b(today|tonight)\b/.test(t)) return day0(now);
    if ((m = t.match(/\bin (\d+|two|three|four|five|six) days\b/))) return addDays(now, +m[1] || NUM[m[1]]);
    const mon = MONTHS.map(x => x + "|" + x.slice(0, 3)).join("|");
    if ((m = t.match(new RegExp("\\b(\\d{1,2})(?:st|nd|rd|th)? (?:of )?(" + mon + ")\\b"))) || (m = t.match(new RegExp("\\b(" + mon + ") (?:the )?(\\d{1,2})(?:st|nd|rd|th)?\\b")))) {
      const n = +m[1] || +m[2], mo = MONTHS.findIndex(x => x.startsWith((/\d/.test(m[1]) ? m[2] : m[1]).slice(0, 3)));
      const d = new Date(now.getFullYear(), mo, n); if (d.getMonth() !== mo) return null;
      return gap(d, now) < 0 ? new Date(now.getFullYear() + 1, mo, n) : d;
    }
    const names = asked ? "sun(?:day)?|mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:rs?|rsday)?|fri(?:day)?|sat(?:urday)?" : "sunday|mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:rs?|rsday)?|fri(?:day)?|saturday";
    const all = [...t.matchAll(new RegExp("\\b(next )?(" + names + ")s?\\b", "g"))].filter(x => !/\bnot (on |this )?$/.test(t.slice(0, x.index)));
    if (all.length) {
      m = all[all.length - 1];
      const wd = DAYS.findIndex(d => d.toLowerCase().startsWith(m[2].slice(0, 3)));
      let add = (wd - now.getDay() + 7) % 7 || 7;
      if (m[1]) { const toSun = (7 - now.getDay()) % 7; if (add <= toSun) add += 7; }
      return addDays(now, add);
    }
    if ((m = t.match(/\b(\d{1,2})(?:st|nd|rd|th)\b/))) {
      const n = +m[1]; let d = new Date(now.getFullYear(), now.getMonth(), n);
      if (gap(d, now) < 0) d = new Date(now.getFullYear(), now.getMonth() + 1, n);
      return d.getDate() === n ? d : null;
    }
    return null;
  }

  // -> {t} exact minute, or {from,to} range, or null
  function findTime(t, asked) {
    const hr = "(\\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)";
    const H = x => /\d/.test(x) ? +x : NUM[x];
    const fix = (h, mi, ap) => { if (h > 23 || mi > 59) return null; if (ap === "pm" && h < 12) h += 12; else if (ap === "am" && h === 12) h = 0; else if (!ap && h >= 1 && h < 9) h += 12; return h * 60 + mi; };
    const eve = /\b(afternoon|evening)\b/.test(t) ? "pm" : undefined;
    let m, at = null;
    if (/\b(noon|midday)\b/.test(t)) at = 720;
    else if ((m = t.match(new RegExp("\\bhalf past " + hr + "\\b(?: ([ap]m))?")))) at = fix(H(m[1]), 30, m[2] || eve);
    else if ((m = t.match(new RegExp("\\bquarter past " + hr + "\\b(?: ([ap]m))?")))) at = fix(H(m[1]), 15, m[2] || eve);
    else if ((m = t.match(new RegExp("\\bquarter to " + hr + "\\b(?: ([ap]m))?")))) { at = fix(H(m[1]), 0, m[2] || eve); if (at !== null) at -= 15; }
    else if ((m = t.match(/\b(\d{1,2}):(\d\d)(?: ([ap]m))?\b/))) at = fix(+m[1], +m[2], m[3] || eve);
    else if ((m = t.match(new RegExp("\\b" + hr + " (thirty|fifteen|30|15|45)\\b(?: ([ap]m))?")))) at = fix(H(m[1]), { thirty: 30, fifteen: 15 }[m[2]] || +m[2], m[3] || eve);
    else if ((m = t.match(new RegExp("\\b" + hr + " ([ap]m)\\b")))) at = fix(H(m[1]), 0, m[2]);
    else if ((m = t.match(new RegExp("\\b" + hr + " o'? ?clock\\b")))) at = fix(H(m[1]), 0, eve);
    else if ((m = t.match(new RegExp("\\b(?:at|around|about|by|after|before|past) " + hr + "\\b(?! (?:days?|people|years?|months?|weeks?))")))) at = fix(H(m[1]), 0, eve);
    else if (asked && (m = t.match(new RegExp("\\b" + hr + "\\b(?! one)"))) && !/\b(that|this|which|first|second|last|any) one\b/.test(t)) at = fix(H(m[1]), 0, eve);
    if (at !== null) {
      if (/\b(after|past)\b/.test(t) && !/\b(half|quarter) past\b/.test(t)) return { from: at, to: 1440, word: "after " + clock(at) };
      if (/\b(before|by)\b/.test(t)) return { from: 0, to: at - 1, word: "before " + clock(at) };
      return { t: at };
    }
    if (/\bmorning\b/.test(t) && !/\bgood morning\b/.test(t)) return { from: 0, to: 719, word: "in the morning" };
    if (/\bafternoon\b/.test(t) && !/\bgood afternoon\b/.test(t)) return { from: 720, to: 1440, word: "in the afternoon" };
    if (/\bevening\b/.test(t) && !/\bgood evening\b/.test(t)) return { from: 990, to: 1440, word: "in the evening" };
    return null;
  }

  const STOP = new Set("and i i'm im calling my for from here want need to the a an is it at on with speaking please would like looking having in so but not just book booking number phone sorry can could you your we he she what how why when where who do does did thanks thank hello hi hey yes no yeah ok okay nope sure wait hmm um uh well actually change don't dont".split(" "));
  function findName(raw, asked) {
    const t = raw.replace(/[’‘]/g, "'").replace(/[^\p{L}\p{M}' .\-]/gu, " ").replace(/\./g, " ").replace(/\s+/g, " ").trim();
    let m = t.match(/\b(?:my name is|my name's|name is|name's|this is|i am called|call me)\s+(.+)/i), explicit = !!m;
    let s = m ? m[1] : asked ? t.replace(/^(?:(?:yes|yeah|ok|okay|sure|um|uh|so|well|hi|hello|it's|its|it is|i'm|i am|that's|that is|for|under|the name|put|please)\b\s*)+/i, "") : "";
    const out = [];
    for (const w of s.split(" ").filter(Boolean)) { if (STOP.has(w.toLowerCase())) break; out.push(w); if (out.length === 3) break; }
    if (!out.length || (!explicit && s.split(" ").length > 4)) return null;
    return out.map(w => w[0].toUpperCase() + w.slice(1)).join(" ");
  }

  const FAQ = [
    ["hours", /\b(opening|closing|hours|timings?)\b|\b(what|when|which|till|until|are|do) .*\b(open|close|closed)\b/, () => "We're open Monday to Saturday, 10 am to 6 pm, with a break from 1 to 2. We're closed on Sundays."],
    ["address", /\b(address|located|location|directions|where (are|is|do))\b/, () => "We're at 12 Orchard Lane, next to the library."],
    ["parking", /\bpark(ing)?\b/, () => "Yes, there's free parking behind the clinic."],
    ["payment", /\b(insurance|upi|credit|debit|cards?|cash|pay|payment)\b/, () => "You can pay by UPI, card or cash after the visit. For insurance, we give you a bill to claim with."],
    ["length", /\bhow long\b|\bhow much time\b/, () => "Each visit takes about 30 minutes."],
    ["robot", /\b(robot|bot|real person|human being|computer|recording|an ai|a machine)\b/, () => "I'm the clinic's automated assistant. I can book visits and answer simple questions, and I can pass you to a person at any time."],
    ["price", /\b(prices?|cost|costs|charges?|fees?|rates?|how much|expensive)\b/, null],
    ["services", /\b(what|which) (services|treatments)\b|\bwhat (can|do) you (do|offer|help)\b/, () => "I can book a check-up, cleaning, toothache visit, whitening or braces consultation."]
  ];
  const YES = /\b(yes|yeah|yep|yup|sure|ok|okay|correct|right|perfect|great|fine|go ahead|please do|confirm|confirmed|book it|sounds good|haan|ha+n ?ji|ji)\b|no problem/;
  const NO = /\b(no|nope|nah|not|wrong|incorrect|don't|nahi|nahin|nothing)\b/;
  const HUMAN = /\b(human|receptionist|agent|operator|representative|manager|staff)\b|\b(speak|talk|connect|transfer|put me)\b.*\b(person|someone|somebody|doctor|dentist)\b|\b(want|need|get|give) (me )?(a |an )?(real |actual )?person\b/;
  const EXISTING = /\b(to|please) (cancel|reschedule)\b|\b(cancel|reschedule|postpone|move)\b.*\b(appointment|booking|visit|it)\b|\b(existing|my) (appointment|booking)\b/;
  const URGENT = /\b(can't|cannot|trouble|difficulty|hard to|struggling to) (breathe|breathing|swallow|swallowing)\b|\b(won't|not|doesn't) stop(ping)? bleeding\b|\bbleeding (a lot|heavily|badly|won't stop)\b|\bknocked out\b|\baccident\b|\bface is (swollen|swelling)\b|\bemergency\b/;
  const BYE = /\b(bye|goodbye|hang up|that's all|that is all|that's it|nothing else)\b/;

  // ---------- dialogue ----------
  function start(now) {
    return { now: now || new Date(), ask: "service", s: { service: null, date: null, time: null, name: null, phone: null }, range: null, offers: [], offerService: null, offerDate: null, part: "", miss: 0, mode: "book", booked: false, view: nextOpen(now || new Date(), now || new Date()) };
  }
  const GREETING = "Hello, Tamarind Dental. I'm the automated assistant. How can I help you today?";
  const firstChips = ["I'd like a cleaning", "I have a toothache", "How much is a check-up?"];

  function question(st) {
    const now = st.now;
    switch (st.ask) {
      case "service": return ["What would you like to come in for?", ["A check-up", "A cleaning", "I have a toothache"]];
      case "date": return st.offerDate ? ["Would " + dayName(st.offerDate, now) + " work?", ["Yes", "Another day"]] : ["Which day suits you?", ["Tomorrow", "Monday afternoon", "The earliest you have"]];
      case "time": return [st.offers.length > 1 ? "Would " + st.offers.map(clock).join(" or ") + " suit you?" : "Would " + clock(st.offers[0]) + " suit you?", [...st.offers.map(clock), "Another day"]];
      case "name": return [st.mode === "message" ? "What's your name, please?" : "What name should I put it under?", ["Meera Joshi"]];
      case "phone": return [st.part ? "What's the rest of the number?" : "And what's the best phone number for you?", st.part ? ["That's the whole number"] : ["98765 43210"]];
      case "confirm": return [SERVICES[st.s.service].label + " on " + dayName(st.s.date, now) + " at " + clock(st.s.time) + ", for " + st.s.name + ", on " + st.s.phone + ". Shall I book it?", ["Yes, book it", "Change the time", "Change the day"]];
      case "change": return ["What should I change: the service, the day, the time, the name or the number?", ["The day", "The time", "The number"]];
      case "more": return ["Is there anything else?", ["No, that's all", "Where are you located?"]];
    }
    return ["", []];
  }

  // Works out the next thing to ask. Checks the diary every time a day or time is involved.
  function advance(st, log) {
    const s = st.s, now = st.now; let pre = "";
    if (st.mode === "message") {
      if (!s.name) st.ask = "name"; else if (!s.phone) st.ask = "phone";
      else { st.ask = "more"; log.push("Message passed to the front desk"); st.passed = true; return "Thank you, " + s.name.split(" ")[0] + ". I've passed this to the front desk and they'll call you on " + s.phone + "."; }
      return pre;
    }
    if (!s.service) { st.ask = "service"; return pre; }
    if (s.date) {
      const g = gap(s.date, now), name = dayName(s.date, now); let why = "";
      if (g < 0 || g > WINDOW) why = "I can only book up to two weeks ahead.";
      else if (s.date.getDay() === 0) why = "We're closed on Sundays.";
      else if (!freeOn(s.date, now).length) why = "There's nothing left " + (g === 0 ? "today." : "on " + name + ".");
      if (why) {
        const base = g < 0 || g > WINDOW ? now : s.date;
        st.offerDate = nextOpen(base, now) || nextOpen(now, now);
        log.push("Diary checked: " + DAYS[s.date.getDay()] + " not available");
        s.date = null; st.ask = "date"; st.view = st.offerDate; return why;
      }
      st.view = s.date;
    }
    if (!s.date) { st.ask = "date"; return pre; }
    const free = freeOn(s.date, now);
    if (s.time !== null) {
      if (!free.includes(s.time)) {
        const inHours = SLOTS.includes(s.time), want = s.time;
        st.offers = [...free].sort((a, b) => Math.abs(a - want) - Math.abs(b - want)).slice(0, 2).sort((a, b) => a - b);
        pre = (want < 600 || want >= 1080 ? "We see patients from 10 am to 6 pm." : inHours ? "Sorry, " + clock(want) + " is taken." : "I don't have a slot at " + clock(want) + ".");
        log.push("Diary checked: " + clock(want) + " not available");
        s.time = null; st.range = null; st.ask = "time"; return pre;
      }
    } else {
      let list = free, r = st.range;
      if (r) { list = free.filter(t => t >= r.from && t <= r.to); if (!list.length) { pre = "I have nothing " + r.word + " that day."; list = free; } }
      st.offers = list.length < 3 ? list : [list[0], list[Math.floor(list.length / 2)]];
      st.range = null; st.ask = "time"; log.push("Diary checked: " + free.length + " free on " + DAYS[s.date.getDay()]);
      return pre || "For " + dayName(s.date, now) + ", I have " + (list.length === 1 ? "one opening." : "a few openings.");
    }
    if (!s.name) { st.ask = "name"; return pre; }
    if (!s.phone) { st.ask = "phone"; return pre; }
    st.ask = "confirm"; return pre;
  }

  function reply(st, raw) {
    const t = norm(raw), s = st.s, log = [], asked = st.ask, now = st.now;
    const out = (say, chips, end) => ({ say: say.trim(), chips: chips || question(st)[1], log, end: !!end });
    const go = (pre, ack) => { const a = advance(st, log), q = question(st); return out([pre, ack, a, q[0]].filter(Boolean).join(" "), q[1]); };
    if (!t) return silence(st);
    st.quiet = 0;

    if (URGENT.test(t)) {
      st.mode = "message"; st.urgent = true; st.booked = false; log.push("Urgent: flagged to staff");
      return go("That sounds urgent, so please don't wait for a booking. If breathing or swallowing is hard, or bleeding won't stop, call 112 or go to the nearest hospital now. I'm also flagging this to our staff.");
    }

    const num = local(digits(t)), phoneish = (asked === "phone" && num.length >= 2 && !/\b[ap]m\b|\d:\d/.test(t)) || (num.length >= 10 && /\d{5}|(\d[ -]?){8}|(\b\w+\b ){8}/.test(t));

    if (!phoneish && (HUMAN.test(t) || EXISTING.test(t)) && st.mode !== "message" && !(st.booked && /\b(move|change|reschedule)\b/.test(t))) {
      const ex = EXISTING.test(t) && !HUMAN.test(t);
      if (ex && !/\bcancel\b/.test(t) && asked === "confirm") { /* changing the booking being made: handled below */ }
      else { st.mode = "message"; s.name = s.name || findName(raw, false); log.push(ex ? "Existing booking: passing to staff" : "Caller asked for a person"); return go(ex ? "Our front desk handles existing bookings, so I'll have them call you back." : "Of course. I'll have someone from the front desk call you back."); }
    }

    // questions
    const faq = !phoneish && FAQ.find(f => f[1].test(t) && !(f[0] === "address" && asked === "name"));
    let pre = "";
    if (faq) {
      const sv = Object.keys(SERVICES).find(k => SERVICES[k].re.test(t)) || (faq[0] === "price" ? s.service : null);
      if (faq[0] === "price") {
        pre = sv ? SERVICES[sv].say[0].toUpperCase() + SERVICES[sv].say.slice(1) + " is " + rupees(SERVICES[sv].price) + "." : "A check-up is " + rupees(400) + ", a cleaning is " + rupees(1200) + ", and a toothache visit is " + rupees(500) + ".";
        log.push("Answered: price");
      } else { pre = faq[2](); log.push("Answered: " + faq[0]); }
      st.miss = 0;
      if (!/\b(book|appointment|come in|can i come|schedule|slot|i want|i'd like|i need|i have)\b/.test(t)) {
        if (sv && !s.service && st.mode === "book") { st.offerService = sv; return out(pre + " Would you like to book one?", ["Yes please", "No, something else"]); }
        const q = question(st); return out(pre + " " + q[0], q[1]);
      }
    }

    // what was said, as booking details
    const got = []; let yes = YES.test(t), no = NO.test(t) && !/no problem/.test(t); if (no) yes = false;
    if (phoneish) {
      const all = local((asked === "phone" ? st.part : "") + digits(t));
      if (all.length === 10 || (all.length > 10 && all.length <= 13)) { s.phone = all.length === 10 ? all.slice(0, 5) + " " + all.slice(5) : all; st.part = ""; got.push("phone"); }
      else if (all.length > 13) { st.part = ""; return out("That came out too long. Could you say the number once more, slowly?"); }
      else { st.part = all; st.miss = 0; return out("I have " + all.split("").join(" ") + " so far. What's the rest of the number?", ["That's the whole number", "Start the number again"]); }
    } else {
      if (asked === "phone" && st.part) {
        if (/\b(start|again|wrong)\b/.test(t)) { st.part = ""; return out("No problem. What's the full number?"); }
        if (yes || /\b(whole|that's (it|all)|all of it|complete)\b/.test(t)) {
          if (st.part.length >= 7) { s.phone = st.part; st.part = ""; got.push("phone"); } else return out("That's only " + st.part.length + " digits, so some are missing. What's the rest?", ["Start the number again"]);
        }
      }
      const wasOffer = st.offerService;
      if (wasOffer) { st.offerService = null; if (yes) { s.service = wasOffer; got.push("service"); } }
      const explicitName = findName(raw, false);
      if (st.mode === "book") {
        for (const k in SERVICES) if (SERVICES[k].re.test(t) && !(faq && s.service)) { if (s.service !== k) { s.service = k; } got.push("service"); break; }
        const d = findDate(t, now, asked === "date" || asked === "change"); if (d) { s.date = d; st.offerDate = null; got.push("date"); }
        const tm = findTime(t, asked === "time");
        if (tm) { if (tm.t !== undefined) { s.time = tm.t; st.range = null; } else { s.time = null; st.range = tm; } got.push("time"); }
        if (!d && /\b(earliest|soonest|as soon as|asap|first available|any ?day|any ?time)\b/.test(t) && ["service", "date", "time"].includes(asked)) {
          if (asked === "time" && /any ?time/.test(t)) s.time = st.offers[0]; else if (!s.date) { s.date = nextOpen(now, now); if (s.time === null) st.range = null; }
          got.push("date");
        }
        if (!got.length && asked === "date" && st.offerDate) { if (yes) { s.date = st.offerDate; st.offerDate = null; got.push("date"); } else if (no || /another|different|other/.test(t)) { st.offerDate = null; return out("No problem. Which day suits you?"); } }
        if (!got.length && asked === "time") {
          if (/\b(first|earlier|either|yes)\b/.test(t) || (yes && !no)) { s.time = st.offers[0]; got.push("time"); }
          else if (/\b(second|later|last|latter)\b/.test(t)) { s.time = st.offers[st.offers.length - 1]; got.push("time"); }
          else if (/\b(another|different|other) day\b/.test(t)) { s.date = null; return go("", "No problem."); }
          else if (no || /\b(another|different|other|else)\b/.test(t)) {
            const rest = freeOn(s.date, now).filter(x => !st.offers.includes(x)).slice(0, 3);
            if (rest.length) { st.offers = rest; return out("I also have " + rest.map(clock).join(", ").replace(/, ([^,]*)$/, " or $1") + ". Would any of those work?"); }
            s.date = null; return go("", "That's all I have that day.");
          }
        }
        const swap = /\b(change|wrong|different|another|not|edit|update|fix)\b/.test(t) || asked === "change";
        if (!got.length && swap && ["confirm", "change", "more", "name", "phone"].includes(asked)) {
          const w = /\b(day|date)\b/.test(t) ? "date" : /\btime\b/.test(t) ? "time" : /\bname\b/.test(t) ? "name" : /\b(number|phone)\b/.test(t) ? "phone" : /\b(service|treatment)\b/.test(t) ? "service" : null;
          if (w && !explicitName) { s[w] = null; if (w === "date") s.time = null; st.booked = false; log.push("Caller is changing the " + ({ date: "day", phone: "number" }[w] || w)); return go("", "Sure."); }
        }
      }
      const nm = explicitName || (asked === "name" && !got.length && !faq && !/\d/.test(t) ? findName(raw, true) : null);
      if (nm) { s.name = nm; got.push("name"); }
    }

    if (got.length) {
      st.miss = 0;
      const changed = st.booked; st.booked = false;
      const L = { service: () => "Service: " + SERVICES[s.service].label, date: () => s.date && "Day: " + DAYS[s.date.getDay()] + " " + s.date.getDate(), time: () => s.time !== null && "Time: " + clock(s.time), name: () => "Name: " + s.name, phone: () => "Phone: " + s.phone };
      for (const g of new Set(got)) { const x = L[g](); if (x) log.push(x); }
      const ack = asked === "confirm" || changed ? "Okay, I've updated that." : got.includes("name") && asked === "name" ? "Thanks, " + s.name.split(" ")[0] + "." : got.includes("service") && asked === "service" ? (s.service === "toothache" ? "Sorry to hear that. Let's get you seen." : "Sure, " + SERVICES[s.service].say + ".") : got.includes("time") && s.time !== null && asked === "time" && freeOn(s.date, now).includes(s.time) ? clock(s.time) + " it is." : "";
      return go(pre, ack);
    }

    if (asked === "confirm") {
      if (yes) { st.booked = true; st.miss = 0; st.ask = "more"; log.push("Booked in the diary"); return out("You're booked. " + dayName(s.date, now)[0].toUpperCase() + dayName(s.date, now).slice(1) + " at " + clock(s.time) + ". Is there anything else?"); }
      if (no) { st.ask = "change"; return out("No problem. " + question(st)[0]); }
    }
    if (asked === "more") {
      if (no || BYE.test(t) || /\bthank/.test(t)) return out(st.passed ? "Thank you for calling Tamarind Dental. Goodbye." : "Thank you for calling Tamarind Dental. See you then. Goodbye.", [], true);
      if (yes) return out("What else can I help with?", ["Where are you located?", "How can I pay?"]);
    }
    if (BYE.test(t)) return out("Thank you for calling Tamarind Dental. Goodbye.", [], true);
    if (pre) return go(pre);
    if (asked === "service" && /\b(book|appointment|visit|come in|schedule|dentist|slot)\b/.test(t)) { st.miss = 0; const q = question(st); return out("Sure, I can book that. " + q[0], q[1]); }
    if (asked === "service" && /^(hi|hello|hey|good (morning|afternoon|evening)|namaste)\b/.test(t) && t.split(" ").length < 4) { const q = question(st); return out("Hello! " + q[0], q[1]); }
    if (/\b(repeat|again|pardon|what did you say|say that)\b/.test(t)) { const q = question(st); return out(q[0], q[1]); }

    st.miss++;
    if (st.miss >= 3 && st.mode === "book") { st.miss = 0; st.mode = "message"; log.push("Not understood 3 times: passing to staff"); return go("I'm sorry, I'm not getting this right. I'll have a person call you back."); }
    log.push("Not understood");
    const q = question(st), hint = { service: "I can book a check-up, cleaning, toothache visit, whitening or braces consultation.", date: "You can say a day, like Monday or tomorrow.", time: "You can say a time, like 4 pm.", name: "Just the name is fine.", phone: "Please say the digits one by one." }[st.ask] || "";
    return out("Sorry, I didn't catch that. " + hint + " " + q[0], q[1]);
  }

  // Nothing heard. Asks again once, then ends the call politely.
  function silence(st) {
    st.quiet = (st.quiet || 0) + 1; const q = question(st);
    if (st.quiet >= 3) return { say: "I can't hear you, so I'll end the call here. Please call again any time. Goodbye.", chips: [], log: ["No answer: call ended"], end: true };
    return { say: (st.quiet === 1 ? "Are you still there? " : "I still can't hear you. ") + q[0], chips: q[1], log: ["Silence"], end: false };
  }
  // Text written for the eye, turned into text for the ear.
  const spoken = x => x.replace(/₹([\d,]+)/g, (_, n) => n.replace(/,/g, "") + " rupees").replace(/\b(\d{5}) (\d{5})\b/g, (_, a, b) => a.split("").join(" ") + ", " + b.split("").join(" ")).replace(/\b\d{7,13}\b/g, n => n.split("").join(" ")).replace(/\b112\b/g, "1 1 2");

  root.Engine = { start, reply, silence, spoken, diary, clock, DAYS, SERVICES, GREETING, firstChips };
})(typeof window === "undefined" ? globalThis : window);
