from importlib.metadata import version

from fastapi import FastAPI

from relife_financial.config.logging import configure_logging
from relife_financial.routes import auth, health
from relife_financial.routes import risk_assessment, arv, renovation_costs, break_even_investment

# Dynamically determine the package name
package_name = __name__.split(".")[0]

# Get version dynamically
package_dist_name = package_name.replace("_", "-")

try:
    __version__ = version(package_dist_name)
except ImportError:
    __version__ = "development"

configure_logging()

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

# Reference renovation costs endpoint
app.include_router(renovation_costs.router)

# Break-even investment endpoint
app.include_router(break_even_investment.router)

# After Renovation Value (ARV) endpoint
app.include_router(arv.router)
