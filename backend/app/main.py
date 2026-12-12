from fastapi import FastAPI

app = FastAPI(
    title="Samanvay API",
    description="Domain-agnostic multi-agent coordination engine",
    version="0.1.0",
)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "project": "Samanvay",
        "stage": "foundation",
    }