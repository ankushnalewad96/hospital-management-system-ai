// node test.js
require("./site/engine.js"); const assert = require("assert"), E = globalThis.Engine;
const NOW = new Date(2027, 0, 1, 9, 0); // a Friday
const show = process.argv.includes("-v"); let n = 0;
function call(name, lines, check) {
  const st = E.start(NOW); let r; const says = [];
  if (show) console.log("\n## " + name);
  for (const l of lines) { r = E.reply(st, typeof l === "function" ? l(st) : l); says.push(r.say); if (show) console.log("  >", typeof l === "function" ? "(pick)" : l, "\n  <", r.say, "|", r.log.join("; ")); }
  try { check(st, r, says); n++; } catch (e) { console.log("FAIL", name, "-", e.message.split("\n")[0], "\n   last:", r.say, JSON.stringify(st.s)); process.exitCode = 1; }
}
const pick = st => E.clock(st.offers[0]);
const eq = assert.strictEqual, has = (a, b) => assert(a.includes(b), `"${a}" lacks "${b}"`);
call("plain booking", ["hi", "I'd like a cleaning", "Monday afternoon", pick, "Meera Joshi", "98765 43210", "yes", "no that's all"], (s, r) => { assert(s.booked && r.end); eq(s.s.date.getDate(), 4); eq(s.s.phone, "98765 43210"); });
call("all in one breath", ["Hi, my name is Ravi Kumar and I need a check-up on Monday", pick, "nine eight seven six five four three two one zero"], s => { eq(s.ask, "confirm"); eq(s.s.name, "Ravi Kumar"); eq(s.s.phone, "98765 43210"); });
call("Sunday closed", ["cleaning on Sunday at 4 pm", "yes"], (s, r, a) => { has(a[0], "closed on Sundays"); eq(s.s.date.getDay(), 1); });
call("no wrong slot is ever held", ["a check-up", "tuesday at 1 pm"], s => { eq(s.s.time, null); eq(s.ask, "time"); });
call("price then yes", ["how much is a cleaning?", "yes please", "tomorrow"], (s, r, a) => { has(a[0], "1,200"); eq(s.s.service, "cleaning"); eq(s.ask, "time"); });
call("question mid-call", ["cleaning", "do you have parking?", "monday"], (s, r, a) => { has(a[1], "parking"); has(a[1], "Which day"); eq(s.ask, "time"); });
call("open on Sunday question", ["cleaning", "are you open on sunday?"], s => eq(s.s.date, null));
call("change at confirm", ["cleaning", "monday", pick, "Meera", "9876543210", "no, make it Tuesday", pick, "actually a check-up"], s => { eq(s.ask, "confirm"); eq(s.s.date.getDate(), 5); eq(s.s.service, "checkup"); });
call("change by field", ["cleaning", "monday", pick, "Meera", "9876543210", "change the number", "91234 56789"], s => { eq(s.ask, "confirm"); eq(s.s.phone, "91234 56789"); });
call("no, then which", ["cleaning", "monday", pick, "Meera", "9876543210", "no", "the name", "Mira Shah"], s => { eq(s.ask, "confirm"); eq(s.s.name, "Mira Shah"); });
call("phone in pieces", ["cleaning", "monday", pick, "Meera", "98 76", "543 210"], s => { eq(s.ask, "confirm"); eq(s.s.phone, "98765 43210"); });
call("double digits", ["cleaning", "monday", pick, "Meera", "nine double eight seven six five triple four two"], s => eq(s.s.phone, "98876 54442"));
call("country code", ["cleaning", "monday", pick, "Meera", "+91 98765 43210"], s => eq(s.s.phone, "98765 43210"));
call("short foreign number", ["cleaning", "monday", pick, "Meera", "5012 3456", "that's the whole number"], s => { eq(s.ask, "confirm"); eq(s.s.phone, "50123456"); });
call("speech p.m. and words", ["toothache", "day after tomorrow", "monday at half past four"], s => assert(s.s.time === 990 || s.ask === "time"));
call("yes to one of two", ["cleaning", "monday", "the second one"], s => eq(s.ask, "name"));
call("other times", ["cleaning", "monday", "anything else?", "another day"], s => eq(s.ask, "date"));
call("earliest", ["I have a toothache, what's the earliest you have", pick], s => eq(s.ask, "name"));
call("too far", ["cleaning", "20th march"], (s, r) => has(r.say, "two weeks"));
call("next friday", ["cleaning next friday"], s => eq(s.s.date.getDate(), 8));
call("not X but Y", ["cleaning", "not monday, tuesday"], s => eq(s.s.date.getDate(), 5));
call("wants a person", ["can I speak to a person", "Asha Rao", "9876543210", "no thanks"], (s, r, a) => { assert(s.passed && r.end && !s.booked); has(a[2], "call you"); });
call("cancel existing", ["I want to cancel my appointment"], s => eq(s.mode, "message"));
call("urgent", ["my tooth got knocked out in an accident"], (s, r) => { has(r.say, "112"); eq(s.mode, "message"); });
call("gives up politely", ["blue elephants", "purple", "seventeen hats"], s => eq(s.mode, "message"));
call("robot question", ["are you a real person?"], (s, r) => has(r.say, "automated"));
call("name with filler", ["cleaning", "monday", pick, "it's Priya Nair"], s => eq(s.s.name, "Priya Nair"));
call("question at name stage", ["cleaning", "monday", pick, "how long does it take?"], s => { eq(s.s.name, null); eq(s.ask, "name"); });
call("refuses at name stage", ["cleaning", "monday", pick, "why do you need that"], s => eq(s.s.name, null));
call("silence x3", ["", "", ""], (s, r) => assert(r.end));
call("change after booking", ["cleaning", "monday", pick, "Meera", "9876543210", "yes", "can you move it to tuesday", pick, "yes"], s => { assert(s.booked); eq(s.s.date.getDate(), 5); });
call("yes is not a name or time", ["cleaning", "monday", pick, "yes"], s => eq(s.s.name, null));
call("cancel mid-booking question", ["I want an appointment", "toothache", "what are your timings", "tomorrow morning"], s => eq(s.ask, "time"));
console.log(n + " calls passed");
// any booking must be a free slot, whatever is said
const W = "yes no monday tuesday sunday tomorrow 4 pm|11 am|at 3|cleaning|toothache|my name is Anu|9876543210|98|another day|change the time|change the day|morning|after 5|first|second|how much|what|friday at noon".split(/\||(?<=^|y|s|o|w) (?=[a-z])/); let bad = 0, booked = 0;
for (let i = 0; i < 4000; i++) { const st = E.start(new Date(2027, 0, 1 + i % 30, 8 + i % 11, 13)); for (let j = 0; j < 25; j++) { const r = E.reply(st, st.ask === "confirm" && Math.random() < .6 ? "yes" : W[Math.random() * W.length | 0]); if (/undefined|NaN|null/.test(r.say) || !r.say) { bad++; console.log("BAD", r.say); } if (st.booked) { booked++; if (!E.diary(st.s.date, st.now).find(x => x.t === st.s.time && x.free)) { bad++; console.log("BAD slot"); } } if (r.end || bad > 5) break; } if (bad > 5) break; }
console.log("random calls: " + booked + " booked turns checked, " + bad + " bad"); if (bad || !booked) process.exitCode = 1;
