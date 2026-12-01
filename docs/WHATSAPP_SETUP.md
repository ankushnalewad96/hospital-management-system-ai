# WhatsApp Setup (Meta WhatsApp Cloud API)

Patients can message the hospital's WhatsApp number to book, check and cancel
appointments, ask questions, or reach a staff member. The same AI receptionist
that runs the web chat answers in English or Arabic.

## What patients get

* **Recognised automatically.** If the WhatsApp number matches a patient's
  mobile on file, they are greeted by name and don't need to identify themselves.
* **New patients register in one message.** Unknown numbers are asked for their
  Emirates ID or MRN, or just their full name; the WhatsApp number is saved as
  their mobile.
* **Tap instead of type.** Greetings show three buttons (Book / My appointments /
  Talk to staff); available slots and appointments to cancel come as a tap-to-pick list.
* **Emergencies first.** Every message is screened; emergencies get "call 998"
  immediately, even when a staff member is handling the chat.
* **Human handoff.** "Talk to a real person" flags the chat for staff. The bot
  then stays quiet (except for emergencies) until staff hand it back, or the
  patient types "start over".
* **Reminders.** A daily job sends a reminder for the next day's appointments.
  Patients can reply STOP to opt out and START to opt back in.

## 1. Meta setup (one time)

1. Create a Meta Business account and an app of type **Business** at
   developers.facebook.com, then add the **WhatsApp** product.
2. Register the hospital's phone number (WhatsApp → API Setup). Note the
   **Phone number ID**.
3. Create a **System User** in Business Settings with the
   `whatsapp_business_messaging` permission and generate a permanent access
   token. (The temporary token on the API Setup page expires after a day.)
4. Copy the **App secret** (App settings → Basic).

## 2. Configure the hospital system

```
HMS_WHATSAPP_ENABLED=1
HMS_WHATSAPP_VERIFY_TOKEN=<any long random string you choose>
HMS_WHATSAPP_APP_SECRET=<app secret>
HMS_WHATSAPP_ACCESS_TOKEN=<system user token>
HMS_WHATSAPP_PHONE_NUMBER_ID=<phone number id>
HMS_WHATSAPP_GRAPH_VERSION=v24.0        # update when Meta deprecates a version
```

Restart the app, then log in as admin and open `GET /api/whatsapp/status` to
confirm every value shows as configured (the secrets themselves are never shown).

## 3. Connect the webhook

In the Meta App Dashboard → WhatsApp → Configuration:

* **Callback URL:** `https://<your-domain>/webhooks/whatsapp` (must be public HTTPS)
* **Verify token:** the same value as `HMS_WHATSAPP_VERIFY_TOKEN`
* Click **Verify and save**, then subscribe to the **messages** field.

Every incoming request is checked against the `X-Hub-Signature-256` signature
using the app secret; anything unsigned or forged is rejected with 403.

## 4. Create the reminder template

WhatsApp only allows free-form replies within 24 hours of the patient's last
message. Reminders go outside that window, so they need an approved template.
In WhatsApp Manager → Message templates, create a **Utility** template named
`appointment_reminder` in English (`en`) and Arabic (`ar`) with three body
variables, for example:

> Hello {{1}}, this is a reminder of your appointment with {{2}} on {{3}}.
> Please bring your Emirates ID and insurance card. Reply to this message to
> reschedule or cancel.

> مرحباً {{1}}، نذكرك بموعدك مع {{2}} بتاريخ {{3}}. يرجى إحضار الهوية الإماراتية
> وبطاقة التأمين. يمكنك الرد على هذه الرسالة لتغيير الموعد أو إلغائه.

Variables sent: 1 = patient first name, 2 = doctor name, 3 = date and time.
The language is picked from the patient's preferred language. If you use
different names or language codes, set `HMS_WHATSAPP_REMINDER_TEMPLATE` and
`HMS_WHATSAPP_REMINDER_TEMPLATE_LANG_EN/_AR`.

## 5. Schedule reminders

Run once a day (for example at 18:00 Dubai time) from cron or your scheduler:

```
flask --app run send-reminders            # tomorrow's appointments
```

Front-desk staff can also press **Send tomorrow's reminders** on the WhatsApp
tab. Each appointment is reminded at most once; opted-out patients are skipped.

## Staff inbox

The **WhatsApp** tab in the staff console lists conversations, marks those that
need staff, shows the full message history (including failed deliveries and the
error from Meta), and lets staff reply or hand the chat back to the AI.
Replies are signed with the staff member's name. Every inbox view and reply is
written to the audit log.

## API reference

| Method | Path | Who |
|---|---|---|
| GET | `/webhooks/whatsapp` | Meta (verification handshake) |
| POST | `/webhooks/whatsapp` | Meta (signed events) |
| GET | `/api/whatsapp/status` | admin |
| GET | `/api/whatsapp/conversations[?needs_human=1]` | front desk |
| GET | `/api/whatsapp/conversations/<wa_id>` | front desk |
| POST | `/api/whatsapp/conversations/<wa_id>/reply` `{text, resolve}` | front desk |
| POST | `/api/whatsapp/conversations/<wa_id>/resolve` | front desk |
| POST | `/api/whatsapp/reminders` `{date?}` | receptionist, admin |

## Limits to know

* Replies are sent while the webhook request is being handled. At high volume,
  move sending to a background queue so the webhook always answers quickly.
* Voice notes, images and locations get a polite "text only" reply.
* Meta's per-number messaging limits and pricing apply; check them in WhatsApp Manager.
