# thesis-agent

Web-based planner and synthesis agent for my B-Thesis on an Intelligent Energy
Management System (LP-based Model Predictive Control) for a ceramic brick plant.

Status: project setup. Design document comes next.

## Commands

- `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` : creates a private Python environment and installs the project into it.
- `.venv/bin/uvicorn thesis_agent.api:app --host 127.0.0.1 --port 8000` : starts the server on your Mac only; open http://127.0.0.1:8000/health to see it is alive.
- `.venv/bin/pytest` : runs all tests.
