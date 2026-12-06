// Date rules the review app computes itself. Same cases as the engine's rules.needs_recheck and
// rules.validity, tested against engine/tests/vectors/recheck.json (see engine/tests/js/dates.test.mjs).
// Dates are ISO strings (YYYY-MM-DD), which compare correctly as strings.

export function needsRecheck(reviewBy, today) {
  return reviewBy != null && reviewBy.slice(0, 10) < today;
}

export function validity(validFrom, validTo, today) {
  if (!validFrom && !validTo) return "unbounded";
  if (validFrom && today < validFrom) return "not_yet_valid";
  if (validTo && today > validTo) return "expired";
  return "valid";
}

// Today's date in a time zone, as YYYY-MM-DD.
export function todayIn(timeZone) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: timeZone || "Europe/Stockholm", year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date());
  const get = (t) => parts.find((p) => p.type === t).value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}
