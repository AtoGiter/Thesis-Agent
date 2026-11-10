# V7b report: spoken replies no longer cut (optional cap)

Root cause: 280-char cap in 4 places (VoiceSession default, voice/confirm.shorten default, assistant SPOKEN_MAX, 200-char SPOKEN_VALUE_MAX).
Final design (owner decision during the task): one setting `voice_max_spoken_chars`, default 0 = no limit; 120..5000 allowed as an optional cap; else a ValidationError naming the field. Env THESIS_VOICE_MAX_SPOKEN_CHARS.
- Default constants only in thesis_agent/core/limits.py (config, assistant, voice import it); app.py binds `partial(answer, spoken_max=...)`, routes pass `max_spoken_chars=` to VoiceSession.
- With a cap: whole sentences/values that fit + "More on screen."/"Mehr auf dem Bildschirm."; lone long sentence cut at a word + phrase; marks kept (also when a lone marked sentence is cut). Confirmation question always full.
- No limit: full spoken form (values + marks, no quotes/pages).
- `say` now gets text on stdin (`-f -`), no argv size limit; no timeouts anywhere; MacPlayer stop path tested with 20 MB fake audio.
RED: first run 23 failed (missing core.limits, spoken_max arg, setting, shorten(more)); GREEN after implementation; second RED/GREEN cycle for the 0 = unlimited change (new/updated tests in test_voice_limit_setting, test_assistant_answers, test_voice_session, test_voice_mac_tts, test_voice_service, test_voice_confirm).
Final: scripts/check 1060 passed.
