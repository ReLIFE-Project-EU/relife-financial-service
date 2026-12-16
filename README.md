# ReLIFE Financial Service

This service estimates the financial returns and risks of building renovation investments. Project partners can compare financing options using expected energy savings, renovation costs, and the investment period, and estimate property value after renovation.

## What it provides

- `POST /risk-assessment` compares financing schemes, including own funds, loans, energy service contracts, and crowdfunding. Monte Carlo simulations return net present value, internal rate of return, return on investment, and simple or discounted payback periods, with uncertainty statistics.
- Investment and annual maintenance costs can be supplied directly or calculated from country-specific reference data and the selected renovation works.
- `POST /arv` estimates after-renovation value and, when baseline energy consumption is supplied, the change in property value. The model was trained on Greek property data. Valuations for other countries also use this Greek-market model.

Output detail ranges from homeowner summaries to distributions for professional analysis.

See the [risk-assessment API reference](docs/API_ARCHITECTURE.md#api-1--risk-assessment-post-risk-assessment) and [property-valuation guide](docs/ARV_API_FRONTEND_CHANGELOG.md) for inputs and outputs.

## Run locally

Requires Python 3.11 and `uv`. From the repository root:

```bash
uv sync --frozen
uv run --frozen run-service
```

Open [API documentation](http://localhost:9090/docs); `GET /health` checks availability. Set `API_HOST` and `API_PORT` to override `0.0.0.0:9090`.

Calculation requests require `SUPABASE_URL`, `SUPABASE_KEY`, `KEYCLOAK_CLIENT_ID`, and `KEYCLOAK_CLIENT_SECRET` in the environment, even without an authentication token. Keep credentials server-side. See [configuration](src/relife_financial/config/settings.py) for authentication defaults.

Run tests with `uv run --frozen pytest`.

## CAPEX and OPEX reference data

The [reference dataset](src/relife_financial/data/countries/) lists prices by country and [renovation measure](src/relife_financial/data/enums.py). `POST /risk-assessment` uses these prices when a request omits CAPEX, OPEX or both.

- **CAPEX** is the upfront investment. Insulation and window prices vary by material and are quoted per m². Equipment prices are fixed or quoted per kW.
- **OPEX** is the annual maintenance cost. Each equipment type has a flat rate regardless of capacity.

Each country has one JSON file named after its two-letter code, such as [ES.json](src/relife_financial/data/countries/ES.json) for Spain. Update prices in the country’s file and cite the source of each new quote.

Check your changes with `uv run --frozen pytest tests/test_cost_datasets.py`.

> [!NOTE]
> The original prices came from the archived [CAPEX](archive/capex-opex/ReLIFE_CAPEX.xlsx) and [OPEX](archive/capex-opex/ReLIFE_OPEX.xlsx) Excel workbooks. The API now reads reference costs from the per-country JSON files.

Licensed under [EUPL-1.2](LICENSE).
