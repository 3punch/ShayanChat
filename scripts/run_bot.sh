#!/usr/bin/env bash
# =============================================================================
# ناظر (supervisor) اجرای ShayanChat روی GitHub Actions
# الگو از scripts/run_bot.sh در 3punch/IRCbot گرفته شده و برای ShayanChat
# (بله/تلگرام + مدل لوکال Ollama) تنظیم شده است.
#
# رفتار:
# - ربات را اجرا می‌کند و در صورت کرش با backoff دوباره بالا می‌آورد.
# - مهلت واقعی از شروع جاب حساب می‌شود: JOB_START_EPOCH (اولین قدم workflow)
#   + JOB_TIMEOUT_MINUTES (پیش‌فرض ۳۴۰؛ ده دقیقه زیر سقف ۳۵۰ دقیقهٔ جاب)
#   تا هیچ setup ـی — حتی دانلود مدل — جاب را از timeout رد نکند.
# - BOT_JOB_MINUTES فقط سقف پشتیبان از شروع خود ناظر است (اگر epoch نبود).
# - BOT_RUN_MINUTES سقف هر اجرای تکی ربات است و از BOT_JOB_MINUTES بزرگ‌تر نیست.
# - اگر روی main کامیت جدید بیاید، ناظر تمیز خارج می‌شود تا ران بعدی با کد تازه بالا بیاید.
# =============================================================================

set -u

BOT_RUN_MINUTES="${BOT_RUN_MINUTES:-315}"
BOT_JOB_MINUTES="${BOT_JOB_MINUTES:-325}"
JOB_TIMEOUT_MINUTES="${JOB_TIMEOUT_MINUTES:-340}"
JOB_START_EPOCH="${JOB_START_EPOCH:-}"
CHECK_UPDATES="${CHECK_UPDATES:-1}"

case "$JOB_START_EPOCH" in
  ''|*[!0-9]*) job_deadline=$(( $(date +%s) + BOT_JOB_MINUTES * 60 )) ;;
  *) job_deadline=$(( JOB_START_EPOCH + JOB_TIMEOUT_MINUTES * 60 )) ;;
esac
attempt=0
backoff=5

log() { printf '%s [supervisor] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

remote_changed() {
  [ "$CHECK_UPDATES" = "1" ] || return 1
  [ -n "${GITHUB_SHA:-}" ] || return 1
  [ "${GITHUB_REF_NAME:-}" = "main" ] || return 1
  local remote
  remote=$(timeout 30 git ls-remote origin refs/heads/main 2>/dev/null | cut -f1)
  [ -n "$remote" ] && [ "$remote" != "$GITHUB_SHA" ]
}

while :; do
  now=$(date +%s)
  remaining=$(( job_deadline - now ))
  if [ "$remaining" -lt 120 ]; then
    log "سهمیه‌ی زمانی این Job به پایان رسید؛ خروج تمیز جهت تحویل به اجرای بعدی."
    exit 0
  fi

  run_minutes=$(( remaining / 60 ))
  [ "$run_minutes" -gt "$BOT_RUN_MINUTES" ] && run_minutes=$BOT_RUN_MINUTES

  if remote_changed; then
    log "کامیت جدید روی شاخه main شناسایی شد؛ خروج تمیز برای اعمال نسخه جدید."
    exit 0
  fi

  attempt=$(( attempt + 1 ))
  log "شروع تلاش #$attempt — ربات به مدت $run_minutes دقیقه اجرا می‌شود."

  RUN_DURATION_MINUTES="$run_minutes" python bot.py
  code=$?

  if [ "$code" -eq 0 ]; then
    log "ربات به صورت تمیز خارج شد (کد ۰)."
    if [ $(( $(date +%s) + 120 )) -ge "$job_deadline" ]; then
      log "پایان بازه زمانی Job؛ خروج موفق."
      exit 0
    fi
    sleep 2
    continue
  fi

  log "ربات با کد $code خارج شد؛ تلاش مجدد بعد از $backoff ثانیه..."
  sleep "$backoff"
  backoff=$(( backoff * 2 ))
  [ "$backoff" -gt 120 ] && backoff=120
done
