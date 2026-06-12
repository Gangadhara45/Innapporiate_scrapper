from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
from concurrent.futures import ThreadPoolExecutor
import uuid
import threading
import time

# Import your blur function
from google_scraper import image_check as actual_run_blur_job

app = FastAPI(title="Inappropriate Image")

# ----- Thread Pool -----

executor = ThreadPoolExecutor(max_workers=5)

# ----- Job Tracking Dictionary -----
job_status = {}  # id -> {"status": "running/completed/failed", "search_query": str, "org_id": int, "personality_id": int}

job_lock = threading.Lock()  # thread-safe updates

# ----- Request Model -----
class BlurCheckRequest(BaseModel):
    org_id: str
    personality_id: str
    search_query: str
    batch_size:int

# ----- Background Worker -----
def updating_details(id, org_id, personality_id, search_query,batch_size):
    """Background worker to run blur check and update job status."""
    with job_lock:
        job_status[id] = {"status": "running", "search_query": search_query,
                              "org_id": org_id, "personality_id": personality_id}

    try:
        actual_run_blur_job(
            org_id=org_id,
            personality_id=personality_id,
            search_query=search_query,
            batch_size=batch_size
        )
        with job_lock:
            job_status[id]["status"] = "completed"
    except Exception as e:
        with job_lock:
            job_status[id]["status"] = "failed"
            job_status[id]["error"] = str(e)


# ----- Endpoint to Submit Job -----
@app.post("/image_check")
def personality_details(payload: BlurCheckRequest):
    if not payload.org_id or not payload.personality_id or not payload.search_query or not payload.batch_size:
        raise HTTPException(status_code=400, detail="org_id, personality_id and search_query are required")

    id = str(uuid.uuid4())

    # Submit job
    executor.submit(updating_details,
                    id,
                    payload.org_id,
                    payload.personality_id,
                    payload.search_query,
                    payload.batch_size)

    return {
        "status": "accepted",
        "id": id,
        "message": f"image check for query: {payload.search_query}"
    }


# ----- Endpoint to Get Job Status -----
@app.get("/status/{id}")
def get_personality_status(id: str):
    with job_lock:
        if id not in job_status:
            raise HTTPException(status_code=404, detail="Job ID not found")
        return job_status[id]


@app.delete("/delete/{id}")
def delete_personality(id: str):
    with job_lock:
        if id not in job_status:
            raise HTTPException(status_code=404, detail="Job ID not found")
        del job_status[id]
    return {"status": "deleted", "id": id, "message": "Job removed successfully"}
