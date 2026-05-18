from fastapi import FastAPI

from audits.fastapi_app import create_app


app: FastAPI = create_app()
