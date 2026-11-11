# Thesis Agent: startup instructions

The app runs on your Mac only, at **http://127.0.0.1:8810/**. Use the Terminal app to start it. Terminal has the microphone permission, so voice works.

## A. Start it by hand (any time)
1. Open the **Terminal** app.
2. Paste this and press Enter:

```bash
cd ~/thesis-agent-arch && THESIS_DB_PATH=$HOME/thesis-data/thesis.db THESIS_LLM_MODEL=qwen3:14b .venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8810
```

3. Wait for `Application startup complete`, then open http://127.0.0.1:8810/.
4. Leave the window open. Press **Ctrl+C** to stop the server.

The Ollama app must be running for reading papers and thinking questions (`ollama list` should show `qwen3:14b`).

## B. Start it automatically at login (recommended)
Terminal starts the server for you each time you log in. Voice works. Do this once.

1. Create the script:

```bash
cat > ~/Desktop/Thesis-Server.command <<'EOF'
#!/bin/zsh
cd ~/thesis-agent-arch
THESIS_DB_PATH=$HOME/thesis-data/thesis.db THESIS_LLM_MODEL=qwen3:14b exec .venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8810
EOF
chmod +x ~/Desktop/Thesis-Server.command
```

2. Open **System Settings, General, Login Items & Extensions**. Under "Open at Login" click **+** and choose `Thesis-Server.command` from the Desktop.
3. Double-click the file once to start it and check that http://127.0.0.1:8810/ loads. If macOS says it is from an unknown developer, right-click the file, choose **Open**, and confirm once.
4. Minimize the Terminal window and leave it open. Closing it stops the server.

To undo it, remove the file from Login Items and delete `~/Desktop/Thesis-Server.command`.

## C. Always-on without a window (no voice)
A background service that restarts itself after a crash. The microphone does not work with it, because no Terminal window exists to hold the permission. Use it only if you never need voice.

Install:
```bash
cat > ~/Library/LaunchAgents/com.thesis-agent.server.plist <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.thesis-agent.server</string>
<key>WorkingDirectory</key><string>/Users/atomac/thesis-agent-arch</string>
<key>ProgramArguments</key><array>
<string>/Users/atomac/thesis-agent-arch/.venv/bin/uvicorn</string>
<string>thesis_agent.api.app:app</string>
<string>--host</string><string>127.0.0.1</string>
<string>--port</string><string>8810</string></array>
<key>EnvironmentVariables</key><dict>
<key>THESIS_DB_PATH</key><string>/Users/atomac/thesis-data/thesis.db</string>
<key>THESIS_LLM_MODEL</key><string>qwen3:14b</string></dict>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>/Users/atomac/thesis-data/server.log</string>
<key>StandardErrorPath</key><string>/Users/atomac/thesis-data/server.log</string>
</dict></plist>
EOF
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.thesis-agent.server.plist
```

Remove:
```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.thesis-agent.server.plist
rm ~/Library/LaunchAgents/com.thesis-agent.server.plist
```

Run only one of B and C. Both use port 8810.

## Check, stop, switch
| Task | Command |
|---|---|
| Is it running? | `lsof -iTCP:8810 -sTCP:LISTEN` (a line of output means yes) |
| Stop whatever uses the port | `kill $(lsof -tiTCP:8810 -sTCP:LISTEN)` (under C it restarts itself; use the Remove commands) |
| Read the log (C only) | `tail -20 ~/thesis-data/server.log` |

## Problems
| Message or symptom | Fix |
|---|---|
| `address already in use` | Something already runs on 8810. Stop it with the kill command above, then start again |
| Microphone could not be used | System Settings, Privacy & Security, Microphone: allow Terminal. Quit Terminal fully (Cmd+Q), reopen it, start the server there. Do not use option C |
| Page does not load | The server is not running. Start it as in A or B |
| Extraction or thinking fails at once | Start the Ollama app |

## After updating the code
Run `cd ~/thesis-agent-arch && git pull && .venv/bin/pip install -e ".[dev]"`, then restart the server.

## Back up your data
Copy `~/thesis-data/thesis.db` to a safe place now and then. It holds all extractions and reviews.
