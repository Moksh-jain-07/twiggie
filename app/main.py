from fastapi import FastAPI
from app.api.auth import router as auth_router
from app.api.restaurants import router as rest_router
from app.api.cart_orders import router as cart_router
from app.services.simulator import start_simulator

app = FastAPI(title="Twiggy Genie")
app.include_router(auth_router)
app.include_router(rest_router)
app.include_router(cart_router)


@app.on_event("startup")
def _startup():
    start_simulator()


@app.get("/health")
def health():
    return {"status": "ok"}

