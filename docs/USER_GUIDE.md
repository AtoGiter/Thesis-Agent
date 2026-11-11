# Thesis Agent: one-page user guide

A thesis assistant that runs only on your Mac. It reads your papers, answers a fixed list of questions about each one with checked quotes, plans your timeline, and listens when you speak. Nothing is sent to any outside service.

## 1. Start it
Open the Terminal app and run:

`cd ~/thesis-agent-arch && THESIS_DB_PATH=$HOME/thesis-data/thesis.db THESIS_LLM_MODEL=qwen3:14b .venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8810`

Leave the window open and open **http://127.0.0.1:8810/**. Press Ctrl+C in the window to stop it. Start it from Terminal if you want voice: Terminal has the microphone permission.
The Ollama app must be running for extraction and thinking questions (`ollama list` shows your models).

## 2. The control panel (home page)
A black panel with symbols. Hover a symbol for half a second to see its word. The **?** button lists every symbol in English and German.
- **Big middle button:** talk to the assistant. The ring shows ready, listening, thinking, speaking or error.
- **Keyboard symbol:** type a question instead. Enter sends.
- **Left knob:** answer language (A = English, Ä = German, arrows = automatic). **Right knob:** rules only or thinking mode.
- **Gauges:** papers read, fields answered, quotes verified, papers reviewed.
- **Top-left symbols:** Papers, Fields, Jobs, Library and Timeline pages.

## 3. Read papers
1. Open the **Papers** page and press **Scan folder** to load your Zotero PDFs.
2. Mark each paper **Confidential** or **OK to send**. Nothing is sent anywhere either way.
3. Choose a model in the **Model** box and press **Extract** (or tick papers and press **Extract selected**). One job runs at a time, and a paper takes several minutes. The **Jobs** page shows progress.

## 4. Review the answers
Press **View results** on a paper. Each answer shows its quotes and pages. Use **Approve**, **Edit** or **Add note**. Your edit is shown instead, and the model's original stays one click away ("model said"). A field the paper does not answer says "not stated".

## 5. Ask and speak
- **Ask box:** type a question in English or German. It answers from your stored results only, with the sources underneath.
- **Voice:** press the microphone, speak, and press it again to send. Space or Enter toggles it. Escape stops the spoken answer.
- It never changes or starts anything without your **Yes**.

## 6. Plan and export
- **Timeline page:** edit your plan. The page symbol at the top right exports a PDF (Deutsch or English) to `~/Documents/ThesisAgent/exports/`.
- **Word export:** on the Papers page, tick papers and press **Export to Word**. Untick "Include quotes and page numbers" for a shorter file.
- Your dataset files are in `~/Documents/ThesisAgent/dataset/`.

## 7. If something goes wrong
| Problem | Fix |
|---|---|
| Extraction does nothing | Start the Ollama app |
| "Address already in use" | Another server uses the port: `kill $(lsof -tiTCP:8810 -sTCP:LISTEN)` and start again |
| Microphone could not be used | Allow Terminal in System Settings, Privacy & Security, Microphone. Quit Terminal fully, reopen it and start the server there |
| Page does not load | The server is not running: start it as in step 1 |

Your data is in `~/thesis-data/thesis.db`. Copy it somewhere safe now and then. More detail is in `README.md` and `ARCHITECTURE.md`.
