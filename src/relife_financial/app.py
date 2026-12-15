from importlib.metadata import version

from fastapi import FastAPI

from relife_financial.config.logging import configure_logging
from relife_financial.routes import auth, health
from relife_financial.routes import risk_assessment, arv, cost_estimate
from relife_financial.pricing.catalogue import get_catalogue

# Dynamically determine the package name
package_name = __name__.split(".")[0]

# Get version dynamically
package_dist_name = package_name.replace("_", "-")

try:
    __version__ = version(package_dist_name)
except ImportError:
    __version__ = "development"

configure_logging()

# Validate the CAPEX catalogue before serving any price.
get_catalogue()

app = FastAPI(
    title="Financial Service APIs",
    description="FastAPI application for all financial indicators",
    version=__version__,
)

#app = FastAPI()

@app.get("/")
async def read_root():
    return {"message": "Welcome to the Financial API. Try /docs for Swagger UI."}



app.include_router(health.router)
app.include_router(auth.router)

# Risk Assessment endpoint
app.include_router(risk_assessment.router)

# Cost estimate endpoint (CAPEX and maintenance, no simulation)
app.include_router(cost_estimate.router)

# After Renovation Value (ARV) endpoint
app.include_router(arv.router)
