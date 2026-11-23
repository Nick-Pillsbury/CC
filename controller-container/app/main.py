"""HTTP API for driving the car."""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Query, Request
from models import MotorResponse, NeutralResponse, SteeringResponse, StatusResponse
from movement import CarController, PCA9685Driver


def create_app(controller: CarController | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if controller is None:
            app.state.controller = CarController(PCA9685Driver())
        yield
        app.state.controller.neutral()  # stop the car on shutdown

    app = FastAPI(title="Controller API", lifespan=lifespan)
    if controller is not None:
        app.state.controller = controller

    def car(request: Request) -> CarController:
        return request.app.state.controller

    @app.get("/status", response_model=StatusResponse)
    def status(request: Request):
        return car(request).status()

    @app.post("/forward", response_model=MotorResponse)
    def forward(request: Request, delta: float = Query(100.0, allow_inf_nan=False)):
        return car(request).forward(delta)

    @app.post("/backward", response_model=MotorResponse)
    def backward(request: Request, delta: float = Query(100.0, allow_inf_nan=False)):
        return car(request).backward(delta)

    @app.post("/left", response_model=SteeringResponse)
    def left(request: Request, deg: float = Query(25.0, allow_inf_nan=False)):
        return car(request).left(deg)

    @app.post("/right", response_model=SteeringResponse)
    def right(request: Request, deg: float = Query(25.0, allow_inf_nan=False)):
        return car(request).right(deg)

    @app.post("/steer", response_model=SteeringResponse)
    def steer(request: Request, deg: float = Query(0.0, allow_inf_nan=False)):
        return car(request).set_angle(deg)

    @app.post("/neutral", response_model=NeutralResponse)
    def neutral(request: Request):
        return car(request).neutral()

    return app


app = create_app()