# Supreme Court Graph – Legal Case Flow

A graph-based application that extracts and visualizes Indian Supreme Court case flows. Users select a year and case from a public S3 bucket, download the judgment PDF and metadata, and view a structured graph (Case Overview, Case Facts, Litigation Journey, Court Reasoning & Outcome, etc.) with expandable nodes.

## Prerequisites

- **Python 3.10+**
- **Node.js 18+**
- **GROQ API key** (for LLM summarization)

## Project Structure

```
Supreme_court_react_project/
├── backend/
│   ├── backend_main.py          # FastAPI server (years, cases, download, graph)
│   ├── s3_download.py           # S3 list/download logic (public bucket)
│   ├── Supremecourt_judgements_graph.py  # PDF extraction + LLM summarization
│   └── Case-documents/          # Downloaded PDFs, metadata JSONs, graph JSONs
├── frontend/
│   ├── src/
│   │   ├── App.jsx              # Year/case selection, download, show graph
│   │   └── GraphView.jsx        # Vertical list with expand/collapse nodes
│   └── package.json
├── requirements.txt
├── .env.example
└── README.md
```

## Setup

1. **Clone the repository**

   ```bash
   git clone <your-repo-url>
   cd Supreme_court_react_project
   ```

2. **Python environment**

   ```bash
   python -m venv venv
   venv\Scripts\activate   # Windows
   pip install -r requirements.txt
   ```

3. **Environment variables**

   ```bash
   copy .env.example .env   # Windows
   # Edit .env and set GROQ_API_KEY=your_actual_key
   ```

4. **Frontend**

   ```bash
   cd frontend
   npm install
   ```

## Running

1. **Backend** (from project root)

   ```bash
   python backend/backend_main.py
   ```

   Or: `python -m backend.backend_main`  
   Server runs at `http://localhost:8000`.

2. **Frontend**

   ```bash
   cd frontend
   npm run dev
   ```

   App runs at `http://localhost:5173`.

## Workflow

1. **Select year** – Dropdown loads years from S3 `aws s3 ls s3://indian-supreme-court-judgments/data/tar/`.
2. **Select case** – Dropdown loads case identifiers from `metadata.index.json` for that year.
3. **Download documents** – Click "Download documents". PDF and metadata JSON are fetched from S3 tars and saved to `backend/Case-documents/`.
4. **Show graph** – Click "Show graph". Backend runs `Supremecourt_judgements_graph.py` (PDF extraction, segment classification, LLM summarization) and returns the graph JSON.
5. **View graph** – Frontend displays a vertical list of nodes (Case Overview, Case Facts, Case Issue, Lower Court, High Court, etc.).
6. **Expand/collapse** – Use +/− on each node to show or hide its content.

## Data Source

- **Public S3 bucket**: [indian-supreme-court-judgments](https://registry.opendata.aws/indian-supreme-court-judgments/)
- **Region**: ap-south-1
- **Access**: No AWS credentials required (public bucket)

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/years` | GET | List available years |
| `/api/cases?year=YYYY` | GET | List case identifiers for year |
| `/api/download?year=YYYY&case_id=...` | GET | Download PDF and metadata to Case-documents |
| `/api/graph?year=YYYY&case_id=...` | GET | Generate graph JSON for downloaded case |

## Graph Pipeline (Supremecourt_judgements_graph.py)

The graph is produced by a two-model pipeline that extracts and summarizes judgment content.

### AI Models

| Model | Purpose |
|-------|---------|
| **Llama 3.1 8B Instant** | Segment classification (chunk → category + text) and, when input exceeds 50k tokens, two-stage compression per category |
| **Llama 3.3 70B Versatile** | Master summarization: single call on structured content to produce the 9-key JSON used for graph nodes |

### Pipeline Flow

1. **PDF extraction** – PyMuPDF extracts text blocks from the judgment PDF.
2. **Chunking** – Blocks are grouped into overlapping chunks (e.g. 5 blocks per chunk, 1 overlap).
3. **Parallel segmentation (8B)** – Each chunk is sent to the 8B model, which returns `{ "category": "CASE_FACTS", "text": "..." }` for each segment. Categories include CASE_FACTS, CASE_ISSUE, PROCEDURAL_HISTORY_LOWER_COURT, APPELLANT_ARGUMENT, etc.
4. **Aggregation** – Segments are grouped by category into one structured text.
5. **Token check** – If total tokens exceed ~50k, each category is compressed by the 8B model; otherwise the full content is used.
6. **Master summarization (70B)** – A single call on the structured content produces the 9-key JSON (case_facts, case_issues, procedural_history_lower_court, procedural_history_high_court, appellant_arguments, respondent_arguments, applicable_law, supreme_court_analysis, final_decision).
7. **Graph conversion** – The 9-key JSON plus Case Overview (from metadata) is converted into `{ nodes, edges }` and written to `*_graph.json`.

## License

Add your license here (e.g. MIT).
