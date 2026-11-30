/**
 * Merge the AI usage dashboard strings into locales/<lng>/app.json.
 *
 * The product uses English text as the translation key with `fallbackLng: "en"`,
 * so the English map is the identity and the other locales only need the
 * strings they actually translate. Running this twice is a no-op.
 */
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const NS = "app";

const en = {
  "AI usage": "AI usage",
  "Installation AI usage": "Installation AI usage",
  Administration: "Administration",
  Today: "Today",
  "Last 7 days": "Last 7 days",
  "Last 30 days": "Last 30 days",
  "All time": "All time",
  "Reporting period": "Reporting period",
  Refresh: "Refresh",
  Previous: "Previous",
  Next: "Next",
  Overview: "Overview",
  "Request history": "Request history",
  Reconciliation: "Reconciliation",
  "Confirmed input tokens": "Confirmed input tokens",
  "Confirmed output tokens": "Confirmed output tokens",
  "Confirmed total tokens": "Confirmed total tokens",
  "Estimated usage": "Estimated usage",
  "Active reserved capacity": "Active reserved capacity",
  "Conservatively held capacity": "Conservatively held capacity",
  "Released capacity": "Released capacity",
  "Unknown-usage requests": "Unknown-usage requests",
  "Request outcomes": "Request outcomes",
  "Request status distribution": "Request status distribution",
  "Confirmed usage by model": "Confirmed usage by model",
  "Confirmed usage by capability": "Confirmed usage by capability",
  "Usage by user": "Usage by user",
  "Usage by capability": "Usage by capability",
  "Usage by model": "Usage by model",
  "Usage by provider": "Usage by provider",
  "Ledger diagnostics": "Ledger diagnostics",
  "Ledgers read": "Ledgers read",
  "Stale reservations": "Stale reservations",
  "Unknown usage": "Unknown usage",
  Truncated: "Truncated",
  Time: "Time",
  Capability: "Capability",
  Model: "Model",
  Category: "Category",
  Tokens: "Tokens",
  Owner: "Owner",
  Name: "Name",
  State: "State",
  Confirmed: "Confirmed",
  Estimated: "Estimated",
  Held: "Held",
  Requests: "Requests",
  "Confirmed tokens": "Confirmed tokens",
  confirmed: "confirmed",
  estimated: "estimated",
  held: "conservatively held",
  reserved: "reserved (in flight)",
  released: "released",
  // Outsider statuses the ledger can report; without these the Persian page
  // fell back to English for every value in the status distribution (C17-R1).
  failed: "failed",
  ambiguous: "ambiguous",
  cancelled: "cancelled",
  "timed out": "timed out",
  "released undispatched": "released undispatched",
  "failed before dispatch": "failed before dispatch",
  "not attempted": "not attempted",
  "No requests in this period.": "No requests in this period.",
  "No requests recorded yet.": "No requests recorded yet.",
  "No requests recorded for this filter.": "No requests recorded for this filter.",
  "No model usage in this period.": "No model usage in this period.",
  "No capability usage in this period.": "No capability usage in this period.",
  "Nothing recorded in this period.": "Nothing recorded in this period.",
  "Nothing needs review in this period.": "Nothing needs review in this period.",
  "Usage could not be loaded.": "Usage could not be loaded.",
  "The reconciliation queue could not be loaded.":
    "The reconciliation queue could not be loaded.",
  "The reservation could not be loaded.": "The reservation could not be loaded.",
  "The decision was refused.": "The decision was refused.",
  "Choose a reservation to review.": "Choose a reservation to review.",
  "Unresolved reservations": "Unresolved reservations",
  Decision: "Decision",
  Review: "Review",
  "Review and retain hold": "Review and retain hold",
  "Release capacity": "Release capacity",
  "Release unavailable": "Release unavailable",
  "Reason code": "Reason code",
  "Reason (required)": "Reason (required)",
  "A reason is required for this decision.": "A reason is required for this decision.",
  "Held capacity": "Held capacity",
  "Reported usage": "Reported usage",
  "none reported": "none reported",
  "Reconciliation history": "Reconciliation history",
  "never attempted": "never attempted",
  "dispatch may have occurred": "dispatch may have occurred",
  "Filter by account id": "Filter by account id",
  "Filter by capability": "Filter by capability",
  "Not measured": "Not measured",
  embeddings: "embeddings",
  unknown: "unknown",
  yes: "yes",
  no: "no",
  "Hard quotas are not enabled on this installation.":
    "Hard quotas are not enabled on this installation.",
  "Release is not available for this reservation: the ledger does not prove it was never sent.":
    "Release is not available for this reservation: the ledger does not prove it was never sent.",
  "Reviewed decisions are audited and cannot be edited. Capacity is only released when the ledger proves the request was never sent.":
    "Reviewed decisions are audited and cannot be edited. Capacity is only released when the ledger proves the request was never sent.",
  "Token usage recorded for your account. Confirmed figures are what the provider reported; everything else is labelled separately and is never added to them.":
    "Token usage recorded for your account. Confirmed figures are what the provider reported; everything else is labelled separately and is never added to them.",
  "Recorded AI usage across every account ledger on this installation. Read-only apart from the reviewed decisions below.":
    "Recorded AI usage across every account ledger on this installation. Read-only apart from the reviewed decisions below.",
  "Reported by the provider for requests that completed.":
    "Reported by the provider for requests that completed.",
  "This is measured usage, not an estimate.": "This is measured usage, not an estimate.",
  "The provider reported nothing, so these tokens are an estimate.":
    "The provider reported nothing, so these tokens are an estimate.",
  "Requests in flight. Not consumption — it has not settled yet.":
    "Requests in flight. Not consumption — it has not settled yet.",
  "The result is unknown, so the full reservation stays charged.":
    "The result is unknown, so the full reservation stays charged.",
  "Provably never sent to a provider.": "Provably never sent to a provider.",
  "Finished without a usable usage figure.": "Finished without a usable usage figure.",
  "Reporting period filter": "Reporting period filter",
  "{{from}}–{{to}} of {{total}}": "{{from}}–{{to}} of {{total}}",
};

const de = {
  "AI usage": "KI-Nutzung",
  "Installation AI usage": "KI-Nutzung der Installation",
  Administration: "Verwaltung",
  Today: "Heute",
  "Last 7 days": "Letzte 7 Tage",
  "Last 30 days": "Letzte 30 Tage",
  "All time": "Gesamter Zeitraum",
  "Reporting period": "Berichtszeitraum",
  Refresh: "Aktualisieren",
  Previous: "Zurück",
  Next: "Weiter",
  Overview: "Übersicht",
  "Request history": "Anfrageverlauf",
  Reconciliation: "Abstimmung",
  "Confirmed input tokens": "Bestätigte Eingabe-Token",
  "Confirmed output tokens": "Bestätigte Ausgabe-Token",
  "Confirmed total tokens": "Bestätigte Token gesamt",
  "Estimated usage": "Geschätzte Nutzung",
  "Active reserved capacity": "Aktive reservierte Kapazität",
  "Conservatively held capacity": "Vorsichtig einbehaltene Kapazität",
  "Released capacity": "Freigegebene Kapazität",
  "Unknown-usage requests": "Anfragen mit unbekannter Nutzung",
  "Request outcomes": "Ergebnisse der Anfragen",
  "Request status distribution": "Verteilung der Anfragestatus",
  "Confirmed usage by model": "Bestätigte Nutzung nach Modell",
  "Confirmed usage by capability": "Bestätigte Nutzung nach Fähigkeit",
  "Usage by user": "Nutzung nach Konto",
  "Usage by capability": "Nutzung nach Fähigkeit",
  "Usage by model": "Nutzung nach Modell",
  "Usage by provider": "Nutzung nach Anbieter",
  "Ledger diagnostics": "Diagnose des Hauptbuchs",
  "Ledgers read": "Gelesene Hauptbücher",
  "Stale reservations": "Veraltete Reservierungen",
  "Unknown usage": "Unbekannte Nutzung",
  Truncated: "Abgeschnitten",
  Time: "Zeit",
  Capability: "Fähigkeit",
  Model: "Modell",
  Category: "Kategorie",
  Tokens: "Token",
  Owner: "Konto",
  Name: "Name",
  State: "Status",
  Confirmed: "Bestätigt",
  Estimated: "Geschätzt",
  Held: "Einbehalten",
  Requests: "Anfragen",
  "Confirmed tokens": "Bestätigte Token",
  confirmed: "bestätigt",
  estimated: "geschätzt",
  held: "vorsichtig einbehalten",
  reserved: "reserviert (in Bearbeitung)",
  released: "freigegeben",
  failed: "fehlgeschlagen",
  ambiguous: "uneindeutig",
  cancelled: "storniert",
  "timed out": "Zeitüberschreitung",
  "released undispatched": "freigegeben ohne Versand",
  "failed before dispatch": "fehlgeschlagen vor dem Versand",
  "not attempted": "nicht versucht",
  "No requests in this period.": "Keine Anfragen in diesem Zeitraum.",
  "No requests recorded yet.": "Noch keine Anfragen erfasst.",
  "No requests recorded for this filter.": "Keine Anfragen für diesen Filter.",
  "No model usage in this period.": "Keine Modellnutzung in diesem Zeitraum.",
  "No capability usage in this period.": "Keine Fähigkeitsnutzung in diesem Zeitraum.",
  "Nothing recorded in this period.": "In diesem Zeitraum wurde nichts erfasst.",
  "Nothing needs review in this period.": "In diesem Zeitraum ist nichts zu prüfen.",
  "Usage could not be loaded.": "Nutzung konnte nicht geladen werden.",
  "The reconciliation queue could not be loaded.":
    "Die Abstimmungswarteschlange konnte nicht geladen werden.",
  "The reservation could not be loaded.": "Die Reservierung konnte nicht geladen werden.",
  "The decision was refused.": "Die Entscheidung wurde abgelehnt.",
  "Choose a reservation to review.": "Wählen Sie eine Reservierung zur Prüfung.",
  "Unresolved reservations": "Ungelöste Reservierungen",
  Decision: "Entscheidung",
  Review: "Prüfen",
  "Review and retain hold": "Prüfen und Einbehalt beibehalten",
  "Release capacity": "Kapazität freigeben",
  "Release unavailable": "Freigabe nicht möglich",
  "Reason code": "Grundcode",
  "Reason (required)": "Begründung (erforderlich)",
  "A reason is required for this decision.": "Für diese Entscheidung ist eine Begründung nötig.",
  "Held capacity": "Einbehaltene Kapazität",
  "Reported usage": "Gemeldete Nutzung",
  "none reported": "keine gemeldet",
  "Reconciliation history": "Verlauf der Abstimmung",
  "never attempted": "nie versucht",
  "dispatch may have occurred": "Versand möglicherweise erfolgt",
  "Filter by account id": "Nach Konto-ID filtern",
  "Filter by capability": "Nach Fähigkeit filtern",
  "Not measured": "Nicht gemessen",
  embeddings: "Einbettungen",
  unknown: "unbekannt",
  yes: "ja",
  no: "nein",
  "Hard quotas are not enabled on this installation.":
    "Harte Kontingente sind auf dieser Installation nicht aktiviert.",
  "Release is not available for this reservation: the ledger does not prove it was never sent.":
    "Für diese Reservierung ist keine Freigabe möglich: Das Hauptbuch belegt nicht, dass sie nie gesendet wurde.",
  "Reviewed decisions are audited and cannot be edited. Capacity is only released when the ledger proves the request was never sent.":
    "Geprüfte Entscheidungen werden protokolliert und können nicht bearbeitet werden. Kapazität wird nur freigegeben, wenn das Hauptbuch belegt, dass die Anfrage nie gesendet wurde.",
  "Token usage recorded for your account. Confirmed figures are what the provider reported; everything else is labelled separately and is never added to them.":
    "Für Ihr Konto erfasste Token-Nutzung. Bestätigte Werte sind die vom Anbieter gemeldeten; alles andere ist getrennt ausgewiesen und wird nie hinzugerechnet.",
  "Recorded AI usage across every account ledger on this installation. Read-only apart from the reviewed decisions below.":
    "Erfasste KI-Nutzung über alle Kontohauptbücher dieser Installation. Schreibgeschützt bis auf die unten geprüften Entscheidungen.",
  "Reported by the provider for requests that completed.":
    "Vom Anbieter für abgeschlossene Anfragen gemeldet.",
  "This is measured usage, not an estimate.": "Dies ist gemessene Nutzung, keine Schätzung.",
  "The provider reported nothing, so these tokens are an estimate.":
    "Der Anbieter hat nichts gemeldet, daher sind diese Token geschätzt.",
  "Requests in flight. Not consumption — it has not settled yet.":
    "Anfragen in Bearbeitung. Kein Verbrauch — noch nicht abgerechnet.",
  "The result is unknown, so the full reservation stays charged.":
    "Das Ergebnis ist unbekannt, daher bleibt die volle Reservierung belastet.",
  "Provably never sent to a provider.": "Nachweislich nie an einen Anbieter gesendet.",
  "Finished without a usable usage figure.": "Beendet ohne verwertbare Nutzungsangabe.",
  "{{from}}–{{to}} of {{total}}": "{{from}}–{{to}} von {{total}}",
};

const fa = {
  "AI usage": "مصرف هوش مصنوعی",
  "Installation AI usage": "مصرف هوش مصنوعی نصب",
  Administration: "مدیریت",
  Today: "امروز",
  "Last 7 days": "۷ روز گذشته",
  "Last 30 days": "۳۰ روز گذشته",
  "All time": "همه زمان‌ها",
  "Reporting period": "بازه گزارش",
  Refresh: "تازه‌سازی",
  Previous: "قبلی",
  Next: "بعدی",
  Overview: "نمای کلی",
  completed: "تکمیل‌شده",
  Capability: "قابلیت",
  "Request history": "تاریخچه درخواست‌ها",
  Reconciliation: "تطبیق",
  "Confirmed input tokens": "توکن ورودی تأییدشده",
  "Confirmed output tokens": "توکن خروجی تأییدشده",
  "Confirmed total tokens": "کل توکن تأییدشده",
  "Estimated usage": "مصرف تخمینی",
  "Active reserved capacity": "ظرفیت رزروشده فعال",
  "Conservatively held capacity": "ظرفیت نگه‌داشته‌شده محتاطانه",
  "Released capacity": "ظرفیت آزادشده",
  "Unknown-usage requests": "درخواست‌های با مصرف نامعلوم",
  "Request outcomes": "نتیجه درخواست‌ها",
  "Request status distribution": "توزیع وضعیت درخواست‌ها",
  "Confirmed usage by model": "مصرف تأییدشده بر اساس مدل",
  "Confirmed usage by capability": "مصرف تأییدشده بر اساس قابلیت",
  "Usage by user": "مصرف بر اساس حساب",
  "Usage by capability": "مصرف بر اساس قابلیت",
  "Usage by model": "مصرف بر اساس مدل",
  "Usage by provider": "مصرف بر اساس ارائه‌دهنده",
  "Ledger diagnostics": "عیب‌یابی دفتر",
  "Ledgers read": "دفترهای خوانده‌شده",
  "Stale reservations": "رزروهای کهنه",
  "Unknown usage": "مصرف نامعلوم",
  Truncated: "ناقص",
  Time: "زمان",
  Capability: "قابلیت",
  Model: "مدل",
  Category: "دسته",
  Tokens: "توکن",
  Owner: "حساب",
  Name: "نام",
  State: "وضعیت",
  Confirmed: "تأییدشده",
  Estimated: "تخمینی",
  Held: "نگه‌داشته‌شده",
  Requests: "درخواست‌ها",
  "Confirmed tokens": "توکن تأییدشده",
  confirmed: "تأییدشده",
  estimated: "تخمینی",
  held: "نگه‌داشته‌شده محتاطانه",
  reserved: "رزروشده (در جریان)",
  released: "آزادشده",
  failed: "ناموفق",
  ambiguous: "مبهم",
  cancelled: "لغوشده",
  "timed out": "زمان‌منقضی",
  "released undispatched": "آزادشده بدون ارسال",
  "failed before dispatch": "ناموفق پیش از ارسال",
  "not attempted": "تلاش‌نشده",
  "No requests in this period.": "در این بازه درخواستی نیست.",
  "No requests recorded yet.": "هنوز درخواستی ثبت نشده است.",
  "No requests recorded for this filter.": "برای این فیلتر درخواستی ثبت نشده است.",
  "No model usage in this period.": "در این بازه مصرف مدلی نیست.",
  "No capability usage in this period.": "در این بازه مصرف قابلیتی نیست.",
  "Nothing recorded in this period.": "در این بازه چیزی ثبت نشده است.",
  "Nothing needs review in this period.": "در این بازه چیزی برای بازبینی نیست.",
  "Usage could not be loaded.": "مصرف بارگذاری نشد.",
  "The reconciliation queue could not be loaded.": "صف تطبیق بارگذاری نشد.",
  "The reservation could not be loaded.": "رزرو بارگذاری نشد.",
  "The decision was refused.": "تصمیم رد شد.",
  "Choose a reservation to review.": "برای بازبینی یک رزرو انتخاب کنید.",
  "Unresolved reservations": "رزروهای حل‌نشده",
  Decision: "تصمیم",
  Review: "بازبینی",
  "Review and retain hold": "بازبینی و حفظ نگه‌داشت",
  "Release capacity": "آزادسازی ظرفیت",
  "Release unavailable": "آزادسازی ممکن نیست",
  "Reason code": "کد دلیل",
  "Reason (required)": "دلیل (الزامی)",
  "A reason is required for this decision.": "برای این تصمیم دلیل لازم است.",
  "Held capacity": "ظرفیت نگه‌داشته‌شده",
  "Reported usage": "مصرف گزارش‌شده",
  "none reported": "گزارش نشده",
  "Reconciliation history": "تاریخچه تطبیق",
  "never attempted": "هرگز تلاش نشده",
  "dispatch may have occurred": "ممکن است ارسال شده باشد",
  "Filter by account id": "فیلتر بر اساس شناسه حساب",
  "Filter by capability": "فیلتر بر اساس قابلیت",
  "Not measured": "اندازه‌گیری نشده",
  embeddings: "تعبیه‌ها",
  unknown: "نامعلوم",
  yes: "بله",
  no: "خیر",
  "Hard quotas are not enabled on this installation.":
    "سهمیه سخت در این نصب فعال نیست.",
  "Release is not available for this reservation: the ledger does not prove it was never sent.":
    "آزادسازی برای این رزرو ممکن نیست: دفتر اثبات نمی‌کند که هرگز ارسال نشده است.",
  "Reviewed decisions are audited and cannot be edited. Capacity is only released when the ledger proves the request was never sent.":
    "تصمیم‌های بازبینی‌شده ثبت و حسابرسی می‌شوند و قابل ویرایش نیستند. ظرفیت تنها زمانی آزاد می‌شود که دفتر اثبات کند درخواست هرگز ارسال نشده است.",
  "Token usage recorded for your account. Confirmed figures are what the provider reported; everything else is labelled separately and is never added to them.":
    "مصرف توکن ثبت‌شده برای حساب شما. ارقام تأییدشده همان چیزی است که ارائه‌دهنده گزارش کرده؛ بقیه جدا برچسب خورده و هرگز به آن افزوده نمی‌شود.",
  "Recorded AI usage across every account ledger on this installation. Read-only apart from the reviewed decisions below.":
    "مصرف ثبت‌شده هوش مصنوعی در همه دفترهای این نصب. جز تصمیم‌های بازبینی‌شده در پایین، فقط‌خواندنی است.",
  "Reported by the provider for requests that completed.":
    "گزارش‌شده توسط ارائه‌دهنده برای درخواست‌های تکمیل‌شده.",
  "This is measured usage, not an estimate.": "این مصرف اندازه‌گیری‌شده است، نه تخمین.",
  "The provider reported nothing, so these tokens are an estimate.":
    "ارائه‌دهنده چیزی گزارش نکرده، پس این توکن‌ها تخمینی هستند.",
  "Requests in flight. Not consumption — it has not settled yet.":
    "درخواست‌های در جریان. مصرف نیست — هنوز تسویه نشده است.",
  "The result is unknown, so the full reservation stays charged.":
    "نتیجه نامعلوم است، پس کل رزرو به‌عنوان مصرف باقی می‌ماند.",
  "Provably never sent to a provider.": "اثبات‌شده که هرگز به ارائه‌دهنده ارسال نشده.",
  "Finished without a usable usage figure.": "پایان‌یافته بدون رقم مصرف قابل استفاده.",
  "{{from}}–{{to}} of {{total}}": "{{from}}–{{to}} از {{total}}",
};

// Parity is strict for zh (missing keys fail the check) and de-AT inherits the
// German wording, so both get the new status tokens too.
const zh = {
  failed: "失败",
  ambiguous: "不确定",
  cancelled: "已取消",
  "timed out": "已超时",
  "released undispatched": "已释放未发送",
  "failed before dispatch": "发送前失败",
  "not attempted": "未尝试",
};

const deAT = {
  failed: "fehlgeschlagen",
  ambiguous: "uneindeutig",
  cancelled: "storniert",
  "timed out": "Zeitüberschreitung",
  "released undispatched": "freigegeben ohne Versand",
  "failed before dispatch": "fehlgeschlagen vor dem Versand",
  "not attempted": "nicht versucht",
};

const LOCALES = { en, de, "fa-IR": fa, zh, "de-AT": deAT };

let changed = 0;
for (const [lng, strings] of Object.entries(LOCALES)) {
  const file = path.join(ROOT, "locales", lng, `${NS}.json`);
  const data = JSON.parse(fs.readFileSync(file, "utf8"));
  let added = 0;
  let repaired = 0;
  for (const [key, value] of Object.entries(strings)) {
    if (!(key in data)) {
      data[key] = value;
      added += 1;
    } else if (data[key] === en[key] && value !== en[key]) {
      // A key that exists with its English value is an untranslated placeholder,
      // not a deliberate choice. Skipping those is how "Overview" and "completed"
      // shipped in English on the Persian dashboard (C17-R1).
      data[key] = value;
      repaired += 1;
    }
  }
  if (added + repaired > 0) {
    fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`, "utf8");
    changed += added + repaired;
    console.log(`${lng}: +${added} added, ${repaired} repaired`);
  } else {
    console.log(`${lng}: up to date`);
  }
}
console.log(`total added: ${changed}`);
