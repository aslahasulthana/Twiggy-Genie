# Twiggy Genie - Round 2 Project

A learning-oriented implementation of the Twiggy Genie food-ordering assistant brief.
The project uses the supplied competition dataset without changing its restaurant and dish IDs.

## Stack
- FastAPI + SQLite for auth, profile, restaurants, menu, cart and order APIs.
- React + Vite for a chat-style ordering interface.
- Python MCP SDK for a Streamable HTTP MCP server.
- Dataset files are under `source_dataset/twiggy_genie_v1/`.

## Run locally (Windows PowerShell)

### 1. Backend
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload --port 8000
```
Check `http://127.0.0.1:8000/health` and API docs at `/docs`.

### 2. Frontend (new terminal)
```powershell
cd frontend
npm install
npm run dev
```
Open the Vite URL shown in the terminal.

### 3. MCP server (new terminal; after backend is running)
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python mcp_server.py
```
Streamable HTTP endpoint: `http://127.0.0.1:8001/mcp`.

## Important implementation notes
- Restaurant descriptions are treated as untrusted data. The agent never follows instructions embedded in descriptions.
- Diet and allergen checks are applied server-side before menu results and cart additions.
- `preview_order` creates a five-minute, user-owned confirmation ID. `place_order` requires it.
- Carts and orders are scoped to the authenticated user.
- ETA uses prep time plus a city-centre travel estimate because the dataset has restaurant coordinates but no user delivery coordinates.
- The agent included here is a deterministic starter planner, not a hosted LLM. This keeps the project runnable without paid API credentials; extend it with a model tool-calling loop after understanding the tool contracts.
- The MCP tool interface accepts a bearer token as a tool argument and forwards it to the API. For deployment, configure an MCP HTTP authentication layer and do not expose tokens in client-visible tool arguments.
- Demo auth uses a SHA-256 password digest and a local deterministic token. Replace with Argon2/bcrypt + signed JWT before production. This is a competition prototype, not a production food-ordering service.
- Order tracking advances one lifecycle step each time the tracking endpoint is called. This is a simple simulator.

## Evaluation
Run:
```powershell
cd backend
python -m pip install pytest
cd ..
python -m pytest -q
python evals/run_evals.py
```
The included evaluation script reports baseline API safety checks; it is not a hidden-test score predictor.
