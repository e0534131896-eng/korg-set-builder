/**
 * Google Apps Script Web App for Korg Pa600 Set Builder bug reports.
 *
 * Setup (one-time, ~2 minutes):
 * 1. Create a new private Google Sheet (do NOT share it publicly).
 * 2. Open Extensions -> Apps Script, delete any placeholder code, and paste this file.
 * 3. Click Deploy -> New deployment -> Select type: Web app.
 *    - Execute as: Me
 *    - Who has access: Anyone
 * 4. Click Deploy, authorize once, and copy the Web App URL ending in /exec.
 * 5. Put that URL in set_builder/bug_report.py (BUG_REPORT_ENDPOINT).
 *
 * Note: After editing this script later, use Deploy -> Manage deployments -> Edit -> New version.
 */

const APP_MARKER = "korg-pa600-set-builder";
const MAX_REPORTS_PER_HOUR = 30;
const RATE_CACHE_KEY = "korg_bug_report_count_hr";
const RATE_TTL_SECONDS = 3600;

const HEADERS = [
  "Timestamp",
  "Version",
  "Channel",
  "OS",
  "Python",
  "Language",
  "Type",
  "Description",
  "Contact",
  "Traceback",
  "Log Tail",
];

function sanitizeCell_(value, maxLen) {
  let s = String(value == null ? "" : value).slice(0, maxLen);
  if (/^[=+\-@\t\r]/.test(s)) {
    s = "'" + s;
  }
  return s;
}

function jsonReply_(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function checkAndIncrementRateLimit_() {
  const cache = CacheService.getScriptCache();
  const current = parseInt(cache.get(RATE_CACHE_KEY) || "0", 10);
  if (current >= MAX_REPORTS_PER_HOUR) {
    return false;
  }
  cache.put(RATE_CACHE_KEY, String(current + 1), RATE_TTL_SECONDS);
  return true;
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return jsonReply_({ ok: false, error: "empty_body" });
    }
    if (e.postData.contents.length > 32000) {
      return jsonReply_({ ok: false, error: "payload_too_large" });
    }

    let body;
    try {
      body = JSON.parse(e.postData.contents);
    } catch (_err) {
      return jsonReply_({ ok: false, error: "invalid_json" });
    }

    if (!body || body.app !== APP_MARKER) {
      return jsonReply_({ ok: false, error: "invalid_app" });
    }

    if (!lock.tryLock(5000)) {
      return jsonReply_({ ok: false, error: "busy" });
    }

    if (!checkAndIncrementRateLimit_()) {
      return jsonReply_({ ok: false, error: "rate_limited" });
    }

    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
    if (sheet.getLastRow() === 0) {
      sheet.appendRow(HEADERS);
    }

    const reportType = body.type === "crash" ? "crash" : "manual";
    const row = [
      new Date().toISOString(),
      sanitizeCell_(body.version, 40),
      sanitizeCell_(body.channel, 32),
      sanitizeCell_(body.os, 120),
      sanitizeCell_(body.python, 32),
      sanitizeCell_(body.language, 16),
      reportType,
      sanitizeCell_(body.description, 2000),
      sanitizeCell_(body.contact, 200),
      sanitizeCell_(body.traceback, 6000),
      sanitizeCell_(body.log_tail, 8000),
    ];
    sheet.appendRow(row);

    return jsonReply_({ ok: true });
  } catch (err) {
    return jsonReply_({ ok: false, error: "server_error" });
  } finally {
    try {
      lock.releaseLock();
    } catch (_e) {
      // Ignore lock release errors if lock was never acquired.
    }
  }
}
