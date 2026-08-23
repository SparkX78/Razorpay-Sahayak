import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.config import get_settings
from app.database import Base, engine, upgrade_local_sqlite_schema
from app.routes import router

settings = get_settings()
logging.basicConfig(level=settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    upgrade_local_sqlite_schema()
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Razorpay Sahayak", version="1.0.0", description="Consent-first subscription recovery orchestration", lifespan=lifespan)
app.include_router(router)
app.mount("/demo", StaticFiles(directory="frontend", html=True), name="demo")
