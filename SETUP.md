# I Can Help — One-time setup

The error **"openai package not installed"** means the `openai` Python package is not installed in the Python you're using.

## Option A: Use a virtual environment (recommended)

From the project directory, run:

```bash
cd "/Users/xiang1err_/Desktop/NU/338/I CAN HELP"

# Create a venv (one time)
python3 -m venv .venv

# Activate it (do this each time you open a new terminal)
source .venv/bin/activate

# Install dependencies (one time)
pip install openai python-dotenv

# Run the CLI
python run_can_help.py "average age of students in three credit courses"
```

## Option B: Install for your user (no venv)

If you prefer not to use a venv:

```bash
pip3 install --user openai python-dotenv
```

Then run:

```bash
python3 run_can_help.py "average age of students in three credit courses"
```

---

Make sure `.env` exists in this folder with:

```
OPENAI_API_KEY=sk-proj-...
```

Then the engine can call the LLM to parse intent and (optionally) rerank rings.
