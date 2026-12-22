"""گارد رگرسیون workflow گیت‌هاب اکشنز: مدل لوکال، بدون API ابری، ناظر IRCbot-style."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "bot.yml").read_text(encoding="utf-8")
SUPERVISOR = (ROOT / "scripts" / "run_bot.sh").read_text(encoding="utf-8")


def test_workflow_uses_local_gemma_and_checks_chat_output():
    assert "gemma4:12b" in WORKFLOW
    assert "gemma3:4b" in WORKFLOW  # مقدار پیش‌فرض قبلی باید ارتقا داده شود
    assert "/api/chat" in WORKFLOW
    assert "think:false" in WORKFLOW
    assert "num_predict:128" in WORKFLOW
    assert ".message.content // \"\"" in WORKFLOW
    assert "ollama pull" in WORKFLOW
    assert "~/.ollama/models" in WORKFLOW  # کش مدل مثل IRCbot


def test_workflow_does_not_use_cloud_api_key():
    # API ابری نباید از Secret تغذیه شود؛ ربات روی رانر عمداً لوکال می‌ماند.
    assert "secrets.API_KEY" not in WORKFLOW
    assert 'API_KEY: ""' in WORKFLOW


def test_workflow_mirrors_ircbot_supervisor_pattern():
    assert "0 * * * *" in WORKFLOW  # کرون ساعتی
    assert "JOB_START_EPOCH" in WORKFLOW
    assert "bash scripts/run_bot.sh" in WORKFLOW
    assert "timeout-minutes: 350" in WORKFLOW


def test_supervisor_recomputes_deadline_from_job_start():
    assert "JOB_START_EPOCH" in SUPERVISOR
    assert 'JOB_TIMEOUT_MINUTES="${JOB_TIMEOUT_MINUTES:-340}"' in SUPERVISOR
    assert 'RUN_DURATION_MINUTES="$run_minutes" python bot.py' in SUPERVISOR


def test_bale_token_comes_from_secret():
    assert "secrets.BALE_BOT_TOKEN" in WORKFLOW


def test_bot_runtime_receives_platform_token_secrets():
    runtime_step = WORKFLOW.split("      - name: Run ShayanChat Bot 24/7", 1)[1]
    runtime_step = runtime_step.split("      - name:", 1)[0]
    assert "BALE_BOT_TOKEN: ${{ secrets.BALE_BOT_TOKEN }}" in runtime_step
    assert "TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}" in runtime_step
    assert "BOT_TOKEN: ${{ secrets.BOT_TOKEN }}" in runtime_step
