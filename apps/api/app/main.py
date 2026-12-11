from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel

from app.library import router as library_router
from app.auth import router as auth_router
from app.config import MAX_TEXT_CHARS, MAX_UPLOAD_BYTES
from app.activity import router as activity_router
from app.generate import router as flashcards_router
from app.reviews import router as reviews_router
from app.study import router as study_router
from app.quiz import router as quiz_router
from app.goals import router as goals_router
from app.text import clean_text, split_into_chunks
from recall_db.database import create_tables
from app.reminders import router as reminders_router
from app.sharing import router as sharing_router
from app.csv_transfer import router as csv_router
from app.images import router as images_router 
from app.tagging import router as tagging_router
from app.profiles import router as profiles_router
from app.sources import router as sources_router
from app.community import router as community_router
from app.ai_edit import router as ai_edit_router

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    create_tables()
    yield


app = FastAPI(title="Recall API", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(library_router)
app.include_router(flashcards_router)
app.include_router(activity_router)
app.include_router(reminders_router)
app.include_router(reviews_router)
app.include_router(study_router)
app.include_router(sharing_router)
app.include_router(quiz_router)
app.include_router(goals_router)
app.include_router(csv_router)

app.include_router(images_router)
app.include_router(tagging_router)
app.include_router(profiles_router)
app.include_router(sources_router)
app.include_router(community_router)
app.include_router(ai_edit_router)

class TextIn(BaseModel):
    text: str


class TextOut(BaseModel):
    text: str
    word_count: int
    chunks: list[str]


@app.get("/api/health")
def health() -> dict[str, str]:
    """Lets the frontend check that the backend is running."""
    return {"status": "ok"}


@app.post("/api/text")
def read_text(body: TextIn) -> TextOut:
    """Accept pasted notes as JSON and return them cleaned up and chunked."""
    return _process(body.text)


@app.post("/api/text/upload")
async def read_text_file(file: UploadFile) -> TextOut:
    """Accept a .txt file of notes and return it cleaned up and chunked."""
    if not (file.filename or "").lower().endswith(".txt"):
        raise HTTPException(status_code=415, detail="Only .txt files are supported.")

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large (max 1 MB).")

    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 text.")

    return _process(raw)


def _process(raw: str) -> TextOut:
    text = clean_text(raw)
    if not text:
        raise HTTPException(status_code=400, detail="Text is empty.")
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=413, detail=f"Text is too long (max {MAX_TEXT_CHARS} characters)."
        )

    return TextOut(text=text, word_count=len(text.split()), chunks=split_into_chunks(text))