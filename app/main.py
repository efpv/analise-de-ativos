from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router

app = FastAPI(
    title="Análise Ativos",
    description="Screener fundamentalista de empresas e bancos da B3 com valuation por dividendos.",
    version="1.0.0",
)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(router)
